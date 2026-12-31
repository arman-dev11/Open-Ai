// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {AtomicArbExecutor} from "../AtomicArbExecutor.sol";

interface VmFork {
    function envOr(string calldata, string calldata) external view returns (string memory);
    function createSelectFork(string calldata url) external returns (uint256);
}

interface IERC20Meta {
    function decimals() external view returns (uint8);
}

interface IQuoterV2 {
    // QuoterV2 implements the STRUCT-parameter form (selector 505980ab).
    // The V1 five-parameter form (f7729d43) reverts on QuoterV2 — observed
    // live from CI via the Python collector and fixed everywhere together.
    struct QuoteExactInputSingleParams {
        address tokenIn;
        address tokenOut;
        uint24 fee;
        address recipient;
        uint256 amountIn;
        uint160 sqrtPriceLimitX96;
    }

    function quoteExactInputSingle(QuoteExactInputSingleParams memory params)
        external
        returns (uint256 amountOut, uint160 sqrtPriceX96After, uint32 initializedTicksCrossed, uint256 gasEstimate);
}

/// @notice GATED mainnet-fork checks. Without ARBITRUM_RPC_URL this test logs
/// ForkCheckSkipped and returns — that is a SKIP, not a pass, and must be reported
/// as NOT RUN. With RPC it performs LOCAL fork reads/simulations only; nothing is
/// broadcast to Arbitrum. Deployment/execution on the real network is prohibited.
contract ForkArbTest {
    VmFork internal constant vm = VmFork(0x7109709ECfa91a80626fF3989D68f67F5b1DD12D);

    // From arb_bot/addresses.py (official-source verified unless noted).
    address internal constant WETH = 0x82aF49447D8a07e3bd95BD0d56f35241523fBab1;
    address internal constant USDC = 0xaf88d065e77c8cC2239327C5EDb3A432268e5831;
    address internal constant QUOTERV2 = 0x61fFE014bA17989E743c5F6cB21bF9697530B21e;
    address internal constant AAVE_POOL = 0x794a61358D6845594F94dc1DB02A252b5b4814aD;
    // DISPUTED secondary listing — this test FAILS LOUDLY if factory() disagrees.
    address internal constant SUSHI_ROUTER = 0x1b02dA8Cb0d097eB8D57A175b88c7D8b47997506;
    address internal constant SUSHI_FACTORY = 0xc35DADB65012eC5796536bD9864eD8773aBc74C4;
    address internal constant UNI_V2_ROUTER = 0x4752ba5DBc23f44D87826276BF6Fd6b1C372aD24;

    event ForkCheckSkipped(string reason);
    event ForkObserved(string key, uint256 value);
    event ForkExecuteOutcome(bool succeeded, string note);

    function _staticWord(address target, bytes memory data) internal view returns (uint256 word, bool ok) {
        (bool success, bytes memory ret) = target.staticcall(data);
        if (!success || ret.length < 32) return (0, false);
        assembly { word := mload(add(ret, 32)) }
        return (word, true);
    }

    function test_ForkReadOnlyChecks() public {
        string memory url = vm.envOr("ARBITRUM_RPC_URL", "");
        if (bytes(url).length == 0) {
            emit ForkCheckSkipped("ARBITRUM_RPC_URL not set: fork checks NOT RUN");
            return;
        }
        vm.createSelectFork(url);
        require(block.chainid == 42161, "fork chainid != 42161");
        emit ForkObserved("block.number", block.number);
        emit ForkObserved("block.timestamp", block.timestamp);

        require(WETH.code.length > 0, "WETH no code");
        require(USDC.code.length > 0, "USDC no code");
        require(QUOTERV2.code.length > 0, "QuoterV2 no code");
        require(AAVE_POOL.code.length > 0, "Aave pool no code");
        require(SUSHI_ROUTER.code.length > 0, "Sushi router no code");

        emit ForkObserved("WETH.decimals", IERC20Meta(WETH).decimals());
        emit ForkObserved("USDC.decimals", IERC20Meta(USDC).decimals());
        require(IERC20Meta(WETH).decimals() == 18, "WETH decimals != 18");
        require(IERC20Meta(USDC).decimals() == 6, "USDC decimals != 6 (native USDC expected)");

        // Sushi router relationship: factory() must equal expected Sushi factory.
        (uint256 factoryWord, bool okF) = _staticWord(SUSHI_ROUTER, abi.encodeWithSignature("factory()"));
        require(okF, "Sushi router factory() call failed");
        emit ForkObserved("SushiRouter.factory()", factoryWord);
        require(address(uint160(factoryWord)) == SUSHI_FACTORY, "SUSHI ROUTER MISMATCH: factory() != expected");

        // Aave flash-loan premium (bps per Aave docs; governance-changeable).
        (uint256 premiumBps, bool okP) =
            _staticWord(AAVE_POOL, abi.encodeWithSignature("FLASHLOAN_PREMIUM_TOTAL()"));
        require(okP, "Aave FLASHLOAN_PREMIUM_TOTAL() call failed");
        emit ForkObserved("Aave.premiumBps", premiumBps);
        require(premiumBps <= 1_000, "Aave premium implausible (>10%)");

        // Uniswap V3 live quotes both directions at the pinned fork block.
        uint256 usdcIn = 10_000 * 1e6;
        (uint256 wethOut, , , ) = IQuoterV2(QUOTERV2).quoteExactInputSingle(
            IQuoterV2.QuoteExactInputSingleParams(USDC, WETH, 500, QUOTERV2, usdcIn, 0)
        );
        emit ForkObserved("UniV3.USDC->WETH.out", wethOut);
        require(wethOut > 0, "UniV3 quote USDC->WETH zero");
        (uint256 usdcOut, , , ) = IQuoterV2(QUOTERV2).quoteExactInputSingle(
            IQuoterV2.QuoteExactInputSingleParams(WETH, USDC, 500, QUOTERV2, wethOut, 0)
        );
        emit ForkObserved("UniV3.roundtrip.out", usdcOut);
        require(usdcOut > 0 && usdcOut < usdcIn, "UniV3 roundtrip must lose to fees/impact");

        // Optional atomic execution attempt on the LOCAL fork only.
        if (keccak256(bytes(vm.envOr("FORK_EXECUTE", ""))) == keccak256(bytes("1"))) {
            _forkExecuteAttempt(usdcIn / 10);
        } else {
            emit ForkCheckSkipped("FORK_EXECUTE != 1: fork execution attempt NOT RUN");
        }
    }

    function _amountsOut(address router, uint256 amountIn, address[] memory path)
        internal view returns (uint256 out)
    {
        (bool success, bytes memory ret) = router.staticcall(
            abi.encodeWithSignature("getAmountsOut(uint256,address[])", amountIn, path));
        require(success && ret.length >= 96, "getAmountsOut failed");
        assembly {
            let len := mload(add(ret, 64))
            out := mload(add(add(ret, 96), mul(sub(len, 1), 32)))
        }
    }

    function _forkExecuteAttempt(uint256 borrow) internal {
        AtomicArbExecutor executor = new AtomicArbExecutor(AAVE_POOL);
        executor.setRouterAllowed(UNI_V2_ROUTER, true);
        executor.setRouterAllowed(SUSHI_ROUTER, true);
        address[] memory pathA = new address[](2);
        pathA[0] = USDC; pathA[1] = WETH;
        address[] memory pathB = new address[](2);
        pathB[0] = WETH; pathB[1] = USDC;
        uint256 mid = _amountsOut(UNI_V2_ROUTER, borrow, pathA);
        uint256 expectedFinal = _amountsOut(SUSHI_ROUTER, mid, pathB);
        uint256 minA = (mid * 99) / 100;
        uint256 minB = (expectedFinal * 99) / 100;
        uint256 executorBefore = IERC20Meta(USDC).decimals() == 6
            ? _balanceOf(USDC, address(executor)) : 0;
        try executor.executeArbitrage(
            USDC, borrow, UNI_V2_ROUTER, SUSHI_ROUTER, pathA, pathB,
            minA, minB, 1 * 1e6, block.timestamp + 600
        ) {
            emit ForkExecuteOutcome(true, "cycle succeeded on local fork; profit swept");
            require(_balanceOf(USDC, address(executor)) == executorBefore,
                "fork success left residue in executor");
        } catch {
            emit ForkExecuteOutcome(false, "cycle reverted atomically on local fork (expected when no edge)");
            require(_balanceOf(USDC, address(executor)) == executorBefore,
                "fork revert left partial state in executor");
        }
    }

    function _balanceOf(address token, address who) internal view returns (uint256 bal) {
        (bool success, bytes memory ret) = token.staticcall(
            abi.encodeWithSignature("balanceOf(address)", who));
        require(success && ret.length >= 32, "balanceOf failed");
        assembly { bal := mload(add(ret, 32)) }
    }
}
