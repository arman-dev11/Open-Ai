// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @notice Minimal ERC-20 mock for LOCAL Foundry tests only. Not a fork test.
contract MockERC20 {
    string public name;
    string public symbol;
    uint8 public decimals;
    uint256 public totalSupply;
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);

    constructor(string memory name_, string memory symbol_, uint8 decimals_) {
        name = name_;
        symbol = symbol_;
        decimals = decimals_;
    }

    function mint(address to, uint256 amount) external {
        totalSupply += amount;
        balanceOf[to] += amount;
        emit Transfer(address(0), to, amount);
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        emit Approval(msg.sender, spender, amount);
        return true;
    }

    function transfer(address to, uint256 amount) external returns (bool) {
        _transfer(msg.sender, to, amount);
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        uint256 allowed = allowance[from][msg.sender];
        require(allowed >= amount, "MockERC20: insufficient allowance");
        if (allowed != type(uint256).max) {
            allowance[from][msg.sender] = allowed - amount;
        }
        _transfer(from, to, amount);
        return true;
    }

    function _transfer(address from, address to, uint256 amount) internal {
        require(balanceOf[from] >= amount, "MockERC20: insufficient balance");
        balanceOf[from] -= amount;
        balanceOf[to] += amount;
        emit Transfer(from, to, amount);
    }
}

interface IFlashReceiver {
    function executeOperation(
        address asset, uint256 amount, uint256 premium, address initiator, bytes calldata params
    ) external returns (bool);
}

/// @notice Mock Aave V3 Pool: lends its minted balance, charges a configurable
/// premium (bps), invokes the receiver callback, then pulls amount+premium.
/// `initiatorOverride` lets tests spoof the initiator to verify validation.
contract MockPool {
    uint256 public premiumBps = 5; // 0.05% like Aave V3 default
    address public initiatorOverride;

    function setPremiumBps(uint256 bps) external { premiumBps = bps; }
    function setInitiatorOverride(address who) external { initiatorOverride = who; }

    function flashLoanSimple(
        address receiverAddress, address asset, uint256 amount, bytes calldata params, uint16
    ) external {
        MockERC20 token = MockERC20(asset);
        uint256 premium = (amount * premiumBps) / 10_000;
        require(token.transfer(receiverAddress, amount), "MockPool: lend failed");
        address initiator = initiatorOverride != address(0) ? initiatorOverride : msg.sender;
        bool ok = IFlashReceiver(receiverAddress).executeOperation(
            asset, amount, premium, initiator, params
        );
        require(ok, "MockPool: callback returned false");
        require(
            token.transferFrom(receiverAddress, address(this), amount + premium),
            "MockPool: repayment pull failed"
        );
    }
}

/// @notice Mock V2-style router. out = amountIn * rateNum / rateDen (floor).
/// Modes: 0 ok, 1 always revert, 2 empty/malformed returndata.
/// Enforces amountOutMin like a real router. Test pre-funds the router with
/// the output token. Multi-hop paths settle only first/last legs (test paths
/// are single-hop); the returned amounts array mirrors that simplification.
contract MockRouter {
    uint8 public mode;
    uint256 public rateNum = 1;
    uint256 public rateDen = 1;

    function setRate(uint256 num, uint256 den) external { rateNum = num; rateDen = den; }
    function setMode(uint8 mode_) external { mode = mode_; }

    function swapExactTokensForTokens(
        uint256 amountIn,
        uint256 amountOutMin,
        address[] calldata path,
        address to,
        uint256
    ) external returns (uint256[] memory amounts) {
        if (mode == 1) revert("MockRouter: forced failure");
        if (mode == 2) {
            assembly { return(0, 0) } // malformed: empty returndata for uint256[] decode
        }
        MockERC20 tokenIn = MockERC20(path[0]);
        MockERC20 tokenOut = MockERC20(path[path.length - 1]);
        uint256 out = (amountIn * rateNum) / rateDen;
        require(out >= amountOutMin, "MockRouter: insufficient output amount");
        require(tokenIn.transferFrom(msg.sender, address(this), amountIn), "MockRouter: pull failed");
        require(tokenOut.transfer(to, out), "MockRouter: payout failed");
        amounts = new uint256[](path.length);
        amounts[0] = amountIn;
        amounts[path.length - 1] = out;
    }
}
