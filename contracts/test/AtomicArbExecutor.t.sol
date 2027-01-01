// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {AtomicArbExecutor} from "../AtomicArbExecutor.sol";
import {MockERC20, MockPool, MockRouter} from "./mocks/Mocks.sol";

/// @dev Minimal cheatcode surface (avoids a forge-std dependency).
interface Vm {
    function warp(uint256) external;
    function prank(address) external;
    function expectRevert() external;
    function expectRevert(bytes calldata) external;
    function assume(bool) external;
}

/// @notice LOCAL mock-based tests for AtomicArbExecutor. These are NOT mainnet-fork
/// tests and prove nothing about live Arbitrum liquidity/prices. See ForkArb.t.sol
/// (gated, NOT RUN without ARBITRUM_RPC_URL) for fork checks.
contract AtomicArbExecutorTest {
    Vm internal constant vm = Vm(0x7109709ECfa91a80626fF3989D68f67F5b1DD12D);

    address internal constant ATTACKER = 0x0000000000000000000000000000000000000Bad;

    MockERC20 internal usdc;
    MockERC20 internal weth;
    MockPool internal pool;
    MockRouter internal routerA;
    MockRouter internal routerB;
    AtomicArbExecutor internal executor;

    address[] internal pathA;
    address[] internal pathB;

    uint256 internal constant BORROW = 10_000 * 1e6; // $10,000 in USDC(6dp)
    uint256 internal constant MIN_PROFIT = 1 * 1e6; // $1

    function setUp() public {
        vm.warp(1_700_000_000);
        usdc = new MockERC20("Mock USDC", "USDC", 6);
        weth = new MockERC20("Mock WETH", "WETH", 18);
        pool = new MockPool();
        routerA = new MockRouter();
        routerB = new MockRouter();
        executor = new AtomicArbExecutor(address(pool));

        // Funding: pool lends USDC; routerA pays WETH; routerB pays USDC.
        usdc.mint(address(pool), 100_000_000 * 1e6);
        weth.mint(address(routerA), 1_000_000 * 1e18);
        usdc.mint(address(routerB), 100_000_000 * 1e6);

        // Leg1 USDC->WETH @3000 USDC/WETH; Leg2 WETH->USDC @3060 (+2% spread).
        routerA.setRate(1e18, 3_000_000_000);
        routerB.setRate(3_060_000_000, 1e18);

        executor.setRouterAllowed(address(routerA), true);
        executor.setRouterAllowed(address(routerB), true);

        pathA.push(address(usdc));
        pathA.push(address(weth));
        pathB.push(address(weth));
        pathB.push(address(usdc));
    }

    // --- helpers ---------------------------------------------------------------
    function _expectedMid(uint256 amount) internal pure returns (uint256) {
        return (amount * 1e18) / 3_000_000_000;
    }

    function _expectedOut(uint256 amount) internal pure returns (uint256) {
        return (_expectedMid(amount) * 3_060_000_000) / 1e18;
    }

    /// @dev Net profit under the standard mock rates (3000 -> 3060, 5bps premium),
    ///      mirroring MockRouter/MockPool integer floor math exactly. Used to pin
    ///      the min-profit threshold and as the fuzz property precondition.
    function _mockProfit(uint256 amount) internal pure returns (uint256) {
        uint256 premium = (amount * 5) / 10_000;
        return _expectedOut(amount) - amount - premium;
    }

    function _execute(uint256 amount, uint256 minOutA, uint256 minOutB, uint256 deadline) internal {
        executor.executeArbitrage(
            address(usdc), amount, address(routerA), address(routerB),
            pathA, pathB, minOutA, minOutB, MIN_PROFIT, deadline
        );
    }

    function _executeDefault(uint256 amount) internal {
        uint256 minA = (_expectedMid(amount) * 99) / 100;
        uint256 minB = (_expectedOut(amount) * 99) / 100;
        _execute(amount, minA, minB, block.timestamp + 600);
    }

    function _err(string memory reason) internal pure returns (bytes memory) {
        return abi.encodeWithSignature("Error(string)", reason);
    }

    function _assert(bool cond, string memory msg_) internal pure {
        require(cond, msg_);
    }

    // --- success paths ---------------------------------------------------------
    function test_SuccessfulProfitableExecution() public {
        uint256 poolBefore = usdc.balanceOf(address(pool));
        uint256 ownerBefore = usdc.balanceOf(address(executor.owner()));
        _executeDefault(BORROW);
        // Pool repaid principal + 5bps premium.
        _assert(usdc.balanceOf(address(pool)) == poolBefore + (BORROW * 5) / 10_000,
            "pool not repaid principal+premium");
        // Profit swept to owner; executor retains nothing (started at zero).
        _assert(usdc.balanceOf(address(executor.owner())) > ownerBefore + MIN_PROFIT,
            "owner profit not swept");
        _assert(usdc.balanceOf(address(executor)) == 0, "executor should retain zero USDC");
        _assert(weth.balanceOf(address(executor)) == 0, "executor should retain zero WETH dust");
    }

    function testFuzz_ProfitableAmounts(uint256 amount) public {
        // Property precondition: the loan must actually clear the $1 min-profit
        // gate under mock math. Amounts are fuzzed from $1 up — the exact
        // threshold (~$51.282051) and everything below it are pinned by the
        // boundary/regression tests, NOT excluded here. Original CI failure:
        // amounts near $1 (profit ~$0.02) can never clear a $1 gate, so the
        // original range asserted success on inputs outside the property.
        vm.assume(amount >= 1 * 1e6 && amount <= 1_000_000 * 1e6);
        vm.assume(_mockProfit(amount) >= MIN_PROFIT);
        uint256 ownerBefore = usdc.balanceOf(address(executor.owner()));
        _executeDefault(amount);
        _assert(usdc.balanceOf(address(executor.owner())) >= ownerBefore + MIN_PROFIT,
            "fuzz: profit below minimum not swept");
        _assert(usdc.balanceOf(address(executor)) == 0, "fuzz: executor residue");
    }

    function test_SuccessWithPreExistingBalanceKeepsItSeparate() public {
        usdc.mint(address(executor), 777_777);
        _executeDefault(BORROW);
        _assert(usdc.balanceOf(address(executor)) == 777_777,
            "pre-existing balance must be untouched by delta accounting");
    }

    function test_RescueTokenOwnerOnly() public {
        usdc.mint(address(executor), 123_456);
        vm.prank(ATTACKER);
        vm.expectRevert(_err("not owner"));
        executor.rescueToken(address(usdc), ATTACKER, 123_456);

        executor.rescueToken(address(usdc), address(this), 123_456);
        _assert(usdc.balanceOf(address(this)) == 123_456, "owner rescue failed");
    }

    // --- failure paths ---------------------------------------------------------
    function test_UnprofitableExecutionReverts() public {
        routerB.setRate(2_900_000_000, 1e18); // adverse: sell @2900 < buy @3000
        vm.expectRevert(_err("unprofitable: reverting"));
        // minOutB=1 (minimal POSITIVE value; zero is rejected on-chain) so the
        // ROUTER succeeds and the executor's own profit gate is the thing that
        // reverts (with the default 99% minOut the router would revert first
        // with "insufficient output amount" — also tested elsewhere). This is
        // the ONLY purpose of the near-zero min: isolating the gate under test.
        _execute(BORROW, (_expectedMid(BORROW) * 99) / 100, 1, block.timestamp + 600);
    }

    function test_PreExistingBalanceCannotMaskLoss() public {
        usdc.mint(address(executor), 5_000_000 * 1e6); // $5M pre-existing
        routerB.setRate(2_900_000_000, 1e18); // losing trade
        vm.expectRevert(_err("unprofitable: reverting"));
        _execute(BORROW, (_expectedMid(BORROW) * 99) / 100, 1, block.timestamp + 600);
        _assert(usdc.balanceOf(address(executor)) == 5_000_000 * 1e6,
            "revert must roll back the whole cycle, pre-existing balance intact");
    }

    function test_UnauthorizedInitiatorReverts() public {
        vm.prank(ATTACKER);
        vm.expectRevert(_err("not owner"));
        _executeDefault(BORROW);
    }

    function test_InvalidCallbackCallerReverts() public {
        vm.prank(ATTACKER);
        vm.expectRevert(_err("caller is not the pool"));
        executor.executeOperation(address(usdc), BORROW, 0, address(executor), "");
    }

    function test_InvalidInitiatorReverts() public {
        pool.setInitiatorOverride(ATTACKER);
        vm.expectRevert(_err("initiator is not this"));
        _executeDefault(BORROW);
    }

    function test_ExcessivePremiumReverts() public {
        pool.setPremiumBps(500); // 5% premium >> 2% spread
        vm.expectRevert(_err("unprofitable: reverting"));
        _executeDefault(BORROW);
    }

    function test_SlippageFailureReverts() public {
        uint256 minB = _expectedOut(BORROW) + 1; // above achievable output
        uint256 minA = (_expectedMid(BORROW) * 99) / 100;
        vm.expectRevert(_err("MockRouter: insufficient output amount"));
        _execute(BORROW, minA, minB, block.timestamp + 600);
    }

    function test_DeadlineFailureReverts() public {
        uint256 minA = (_expectedMid(BORROW) * 99) / 100;
        uint256 minB = (_expectedOut(BORROW) * 99) / 100;
        vm.expectRevert(_err("deadline passed"));
        _execute(BORROW, minA, minB, block.timestamp - 1);
    }

    function test_RouterFailureReverts() public {
        routerA.setMode(1);
        vm.expectRevert(_err("MockRouter: forced failure"));
        _executeDefault(BORROW);
    }

    function test_MalformedReturndataReverts() public {
        routerA.setMode(2); // empty returndata where uint256[] expected
        vm.expectRevert();
        _executeDefault(BORROW);
    }

    function test_ZeroOutputRouterReverts() public {
        routerA.setRate(0, 1); // zero-liquidity venue analogue: no mid received
        vm.expectRevert(_err("MockRouter: insufficient output amount"));
        _execute(BORROW, 1, 1, block.timestamp + 600);
    }

    // --- min-profit gate boundary (exact, computed from mock floor math) -----
    // Threshold: _mockProfit(51282050)=999999 < MIN_PROFIT;
    //            _mockProfit(51282051)=1000000 == MIN_PROFIT;
    //            _mockProfit(51282101)=1000001 == MIN_PROFIT + 1.
    function test_BoundaryBelowMinProfitReverts() public {
        uint256 amount = 51_282_050; // $51.282050 — one unit below threshold
        _assert(_mockProfit(amount) == MIN_PROFIT - 1, "boundary premise: profit = MIN-1");
        vm.expectRevert(_err("unprofitable: reverting"));
        _executeDefault(amount);
    }

    function test_BoundaryAtMinProfitSucceeds() public {
        uint256 amount = 51_282_051; // $51.282051 — exact threshold
        _assert(_mockProfit(amount) == MIN_PROFIT, "boundary premise: profit = MIN");
        uint256 ownerBefore = usdc.balanceOf(address(executor.owner()));
        _executeDefault(amount);
        _assert(usdc.balanceOf(address(executor.owner())) == ownerBefore + MIN_PROFIT,
            "at-threshold profit must sweep exactly");
        _assert(usdc.balanceOf(address(executor)) == 0, "at-threshold: executor residue");
    }

    function test_BoundaryAboveMinProfitSucceeds() public {
        uint256 amount = 51_282_101; // first amount with profit = MIN + 1
        _assert(_mockProfit(amount) == MIN_PROFIT + 1, "boundary premise: profit = MIN+1");
        uint256 ownerBefore = usdc.balanceOf(address(executor.owner()));
        _executeDefault(amount);
        _assert(usdc.balanceOf(address(executor.owner())) == ownerBefore + MIN_PROFIT + 1,
            "above-threshold profit must sweep exactly");
    }

    function test_OriginalFuzzCounterexampleReverts() public {
        // Regression for the original CI failure: a $10 loan is a VALID input
        // (routers execute honestly) whose ~$0.19 profit simply cannot clear
        // the $1 gate. The executor behaved correctly; the fuzz property's
        // precondition was wrong. Preserved here so the bound fix cannot hide it.
        uint256 amount = 10 * 1e6;
        _assert(_mockProfit(amount) == 194_999, "counterexample premise: profit $0.194999");
        vm.expectRevert(_err("unprofitable: reverting"));
        _executeDefault(amount);
    }

    function test_SmallLoanAboveGateSucceeds() public {
        // Small realistic size, retained alongside the $10k default and $1M fuzz max.
        _executeDefault(100 * 1e6); // $100 -> profit $1.949999 > $1 gate
    }

    function test_ZeroAmountOutMinRejected() public {
        // Production cannot silently disable slippage protection: the owner
        // is the only caller, and even the owner cannot pass a zero minimum.
        vm.expectRevert(_err("zero amountOutMin"));
        _execute(BORROW, 0, (_expectedOut(BORROW) * 99) / 100, block.timestamp + 600);
        vm.expectRevert(_err("zero amountOutMin"));
        _execute(BORROW, (_expectedMid(BORROW) * 99) / 100, 0, block.timestamp + 600);
    }

    function test_LyingRouterBelowMinimumRejectedLeg1() public {
        // Router returns SUCCESS with an honest amounts array below amountOutMin
        // (no router-side enforcement): the executor's own leg check must reject.
        routerA.setMode(4);
        routerA.setRate(5e17, 3_000_000_000); // half the honest mid output
        vm.expectRevert(_err("leg1 output below minimum"));
        _executeDefault(BORROW);
    }

    function test_LyingRouterBelowMinimumRejectedLeg2() public {
        routerB.setMode(4);
        routerB.setRate(1_530_000_000, 1e18); // half the honest final output
        vm.expectRevert(_err("leg2 output below minimum"));
        _executeDefault(BORROW);
    }

    function test_LyingRouterFalseReportRejected() public {
        // Router REPORTS the honest output but transfers 0: leg-1 amount check
        // passes on the lie, so the mid-balance check must catch it.
        routerA.setMode(5);
        vm.expectRevert(_err("no mid balance after leg 1"));
        _executeDefault(BORROW);
    }

    function test_RouterNotAllowlistedReverts() public {
        MockRouter rogue = new MockRouter();
        rogue.setRate(1e18, 3_000_000_000);
        weth.mint(address(rogue), 1_000_000 * 1e18);
        vm.expectRevert(_err("routerA not allowed"));
        executor.executeArbitrage(
            address(usdc), BORROW, address(rogue), address(routerB),
            pathA, pathB, 1, 1, MIN_PROFIT, block.timestamp + 600
        );
    }

    function test_ReentrantRouterCannotSpoofOrNest() public {
        // Slither `reentrancy-balance` disposition evidence: an allowlisted-but-
        // hostile router reentering mid-swap cannot spoof the pool callback,
        // cannot nest executeArbitrage (locked + onlyOwner), and cannot rescue.
        // The honest swap then completes behind the atomic profit gate.
        usdc.mint(address(executor), 777_777); // rescue bait must survive untouched
        routerA.setMode(3);
        routerA.setAttackTarget(address(executor));
        _executeDefault(BORROW);
        _assert(routerA.callbackSpoofBlocked(), "callback spoof must be blocked");
        _assert(routerA.nestedExecuteBlocked(), "nested execute must be blocked");
        _assert(routerA.nestedRescueBlocked(), "nested rescue must be blocked");
        _assert(usdc.balanceOf(address(executor)) == 777_777,
            "pre-existing balance must be untouched by reentry attempts");
    }

    function test_PausedRevertsAndOwnerControl() public {
        vm.prank(ATTACKER);
        vm.expectRevert(_err("not owner"));
        executor.setPaused(true);

        executor.setPaused(true);
        vm.expectRevert(_err("paused"));
        _executeDefault(BORROW);

        executor.setPaused(false);
        _executeDefault(BORROW); // works again after unpause
    }
}
