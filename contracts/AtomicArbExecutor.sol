// SPDX-License-Identifier: MIT
pragma solidity ^0.8.26;

/// @notice Minimal ERC-20 surface used by the executor.
interface IERC20 {
    function balanceOf(address account) external view returns (uint256);
    function approve(address spender, uint256 amount) external returns (bool);
    function transfer(address to, uint256 amount) external returns (bool);
}

/// @notice Aave V3 Pool: single-asset flash loans (flashLoanSimple).
interface IPool {
    function flashLoanSimple(
        address receiverAddress,
        address asset,
        uint256 amount,
        bytes calldata params,
        uint16 referralCode
    ) external;
}

/// @notice UniswapV2-style router surface (SushiSwap V2 Router / Uniswap V2 Router02).
/// NOTE: Uniswap V3 SwapRouter02 does NOT expose this interface. A V3 leg needs a
/// separate adapter; this v1 executor deliberately supports V2-router legs only.
interface IRouterV2 {
    function swapExactTokensForTokens(
        uint256 amountIn,
        uint256 amountOutMin,
        address[] calldata path,
        address to,
        uint256 deadline
    ) external returns (uint256[] memory amounts);
}

/// @title AtomicArbExecutor (DRAFT — UNAUDITED, DO NOT DEPLOY WITH FUNDS)
/// @notice Owner-initiated Aave flash-loan arbitrage executor for two V2-router legs:
///         borrow asset -> swap on routerA -> swap back on routerB -> repay + premium.
/// @dev Safety properties (mirrored in arb_bot/risk.py and covered by Python tests):
///      1. The whole transaction reverts unless the final balance covers
///         principal + premium + owner-set minProfit. Worst case is gas spent.
///      2. Routers must be allowlisted by the owner (no arbitrary-call passthrough).
///      3. executeOperation only accepts calls from the Aave Pool it borrowed from,
///         with initiator == this contract.
///      4. Reentrancy lock + owner pause switch.
///      5. Per-leg amountOutMin (> 0, enforced on-chain) vs quote drift.
///      INDEPENDENT AUDIT + fork tests are mandatory before any real deployment.
contract AtomicArbExecutor {
    address public immutable pool;
    address public owner;
    bool public paused;
    bool private _locked;

    mapping(address => bool) public routerAllowed;

    /// @notice Flash-loan callback parameters (struct keeps the callback stack shallow).
    struct SwapParams {
        address routerA;
        address routerB;
        address[] pathA;
        address[] pathB;
        uint256 amountOutMinA;
        uint256 amountOutMinB;
        uint256 minProfit;
        uint256 deadline;
    }

    event ArbitrageExecuted(
        address indexed asset, uint256 borrowed, uint256 premium,
        uint256 profit, address indexed routerA, address indexed routerB
    );
    event RouterAllowanceSet(address indexed router, bool allowed);
    event PausedSet(bool paused);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);

    modifier onlyOwner() {
        require(msg.sender == owner, "not owner");
        _;
    }

    modifier nonReentrant() {
        require(!_locked, "reentrant");
        _locked = true;
        _;
        _locked = false;
    }

    constructor(address pool_) {
        require(pool_ != address(0), "pool zero");
        pool = pool_;
        owner = msg.sender;
    }

    function setRouterAllowed(address router, bool allowed) external onlyOwner {
        require(router != address(0), "router zero");
        routerAllowed[router] = allowed;
        emit RouterAllowanceSet(router, allowed);
    }

    function setPaused(bool paused_) external onlyOwner {
        paused = paused_;
        emit PausedSet(paused_);
    }

    function transferOwnership(address newOwner) external onlyOwner {
        require(newOwner != address(0), "new owner zero");
        emit OwnershipTransferred(owner, newOwner);
        owner = newOwner;
    }

    /// @notice Start a flash-loan arbitrage. Only the owner may initiate.
    /// @param asset Borrow token (e.g. native USDC on Arbitrum).
    /// @param amount Amount to borrow (smallest units).
    /// @param routerA First-leg router (allowlisted), sells `asset` for the mid token.
    /// @param routerB Second-leg router (allowlisted), sells the mid token back to `asset`.
    /// @param pathA Swap path for leg 1; pathA[0] must be `asset`.
    /// @param pathB Swap path for leg 2; pathB[0] must equal pathA's last token,
    ///        pathB's last token must be `asset`.
    /// @param amountOutMinA Minimum mid-token output for leg 1. Must be > 0:
    ///        zero is rejected so slippage protection cannot be silently disabled.
    /// @param amountOutMinB Minimum final output for leg 2 (before premium/profit
    ///        checks). Must be > 0 for the same reason.
    /// @param minProfit Minimum net profit (in `asset` smallest units) required for
    ///        the transaction not to revert. Set from the off-chain profit engine.
    /// @param deadline Unix timestamp after which the swaps must not execute.
    function executeArbitrage(
        address asset,
        uint256 amount,
        address routerA,
        address routerB,
        address[] calldata pathA,
        address[] calldata pathB,
        uint256 amountOutMinA,
        uint256 amountOutMinB,
        uint256 minProfit,
        uint256 deadline
    ) external onlyOwner nonReentrant {
        require(!paused, "paused");
        require(routerAllowed[routerA], "routerA not allowed");
        require(routerAllowed[routerB], "routerB not allowed");
        require(pathA.length >= 2 && pathB.length >= 2, "path too short");
        require(pathA[0] == asset, "pathA must start at asset");
        require(pathB[pathB.length - 1] == asset, "pathB must end at asset");
        require(pathB[0] == pathA[pathA.length - 1], "legs do not connect");
        require(pathA[pathA.length - 1] != asset, "mid token must differ from asset");
        require(amountOutMinA > 0 && amountOutMinB > 0, "zero amountOutMin");

        bytes memory params = abi.encode(SwapParams({
            routerA: routerA,
            routerB: routerB,
            pathA: pathA,
            pathB: pathB,
            amountOutMinA: amountOutMinA,
            amountOutMinB: amountOutMinB,
            minProfit: minProfit,
            deadline: deadline
        }));
        IPool(pool).flashLoanSimple(address(this), asset, amount, params, 0);
    }

    /// @notice Aave flash-loan callback (flashLoanSimple). Pool-only.
    /// @dev Deliberately NOT `nonReentrant`: the lock is already held by
    ///      `executeArbitrage` across the `flashLoanSimple` call that invokes
    ///      this callback, so applying the modifier here would self-revert.
    ///      Authentication is `msg.sender == pool` + `initiator == this`, and
    ///      Slither's `reentrancy-balance` notes on `_executeSwaps` are triaged
    ///      on that basis (see TEST_EVIDENCE.md): routers are owner-allowlisted,
    ///      nested owner functions stay locked/`onlyOwner`, and the whole cycle
    ///      is atomic behind the balance-delta profit gate.
    function executeOperation(
        address asset,
        uint256 amount,
        uint256 premium,
        address initiator,
        bytes calldata params
    ) external returns (bool) {
        require(msg.sender == pool, "caller is not the pool");
        require(initiator == address(this), "initiator is not this");
        require(!paused, "paused");

        SwapParams memory p = abi.decode(params, (SwapParams));

        require(block.timestamp <= p.deadline, "deadline passed");

        // Balance-delta accounting: measure from the balance at callback entry
        // (which includes the flash-loaned principal just received). An absolute
        // final-balance check could be masked by funds this contract already held.
        uint256 startBalance = IERC20(asset).balanceOf(address(this));

        uint256 profit = _executeSwaps(asset, amount, premium, startBalance, p);
        emit ArbitrageExecuted(asset, amount, premium, profit, p.routerA, p.routerB);
        return true;
    }

    /// @dev Runs both swap legs in its own stack frame (keeps executeOperation shallow),
    ///        enforces the atomic profit gate, approves repayment, sweeps profit.
    ///        Pre-existing balance (startBalance - amount) is never counted as profit
    ///        and remains recoverable via rescueToken.
    function _executeSwaps(
        address asset,
        uint256 amount,
        uint256 premium,
        uint256 startBalance,
        SwapParams memory p
    ) internal returns (uint256 profit) {
        // Leg 1: asset -> mid on routerA.
        require(IERC20(asset).approve(p.routerA, amount), "approve A failed");
        uint256[] memory amountsA = IRouterV2(p.routerA).swapExactTokensForTokens(
            amount, p.amountOutMinA, p.pathA, address(this), p.deadline
        );
        // Verify the router's reported output (defense in depth beyond its own
        // amountOutMin enforcement; a malformed/short array reverts here).
        require(amountsA[p.pathA.length - 1] >= p.amountOutMinA, "leg1 output below minimum");

        // Leg 2: full mid balance -> asset on routerB.
        address mid = p.pathA[p.pathA.length - 1];
        uint256 midBalance = IERC20(mid).balanceOf(address(this));
        require(midBalance > 0, "no mid balance after leg 1");
        require(IERC20(mid).approve(p.routerB, midBalance), "approve B failed");
        uint256[] memory amountsB = IRouterV2(p.routerB).swapExactTokensForTokens(
            midBalance, p.amountOutMinB, p.pathB, address(this), p.deadline
        );
        require(amountsB[p.pathB.length - 1] >= p.amountOutMinB, "leg2 output below minimum");

        // Atomic profit gate: revert (no principal loss) unless clearly profitable.
        // startBalance already includes the borrowed principal, so the contract must
        // end with startBalance + premium + minProfit before the Pool pulls its owed.
        uint256 finalBalance = IERC20(asset).balanceOf(address(this));
        require(
            finalBalance >= startBalance + premium + p.minProfit,
            "unprofitable: reverting"
        );

        // Repay principal+premium via allowance to the Pool; sweep profit to owner.
        require(IERC20(asset).approve(pool, amount + premium), "approve pool failed");
        profit = finalBalance - startBalance - premium;
        if (profit > 0) {
            require(IERC20(asset).transfer(owner, profit), "profit transfer failed");
        }
    }

    /// @notice Recover tokens accidentally sent to (or left over in) this contract.
    /// Owner-only; never callable mid-callback (nonReentrant). The executor should
    /// normally hold no funds between transactions.
    function rescueToken(address token, address to, uint256 amount) external onlyOwner nonReentrant {
        require(token != address(0) && to != address(0), "zero address");
        require(IERC20(token).transfer(to, amount), "rescue transfer failed");
    }

    function rescueEther(address payable to, uint256 amount) external onlyOwner nonReentrant {
        require(to != address(0), "zero address");
        (bool ok, ) = to.call{value: amount}("");
        require(ok, "rescue ether failed");
    }

    receive() external payable {}
}
