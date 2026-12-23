# Datachain contracts

Hardhat project for the Datachain Solidity contract. The contract stores one-minute segment anchors so the backend can verify recordings later.

`Datachain.sol` records camera id, start and end times, IPFS CID, and SHA-256 segment hash. The deployer is the owner and the only writer.

The backend writes with Web3.py `anchorSegment` and reads with `getSegment`. The frontend does not call this contract.

See the root [`README.md`](../README.md) for full local startup.

## Stack

- Solidity **0.8.28** in [`hardhat.config.ts`](hardhat.config.ts). The contract pragma is `^0.8.24`.
- **Hardhat 3** with `@nomicfoundation/hardhat-toolbox-viem`
- TypeScript tests using Viem and Node.js `node:test`
- `"type": "module"` in [`package.json`](package.json)

## Prerequisites

- **Node.js 22+** and npm. Hardhat 3 requires Node.js 22+. This is also the recommended Node.js version for the overall project.

## Commands

From `contracts/`:

```bash
npm install
npm run compile
npm test
```

Equivalent: `npx hardhat compile` and `npx hardhat test`.

CI runs compile and test.

## Deploy to Polygon Amoy

Use **testnet only** (chain id **80002**). Do not use a mainnet key. Fund the deployer with Amoy POL from a faucet.

1. Copy [`.env.example`](.env.example) to `.env` and set `AMOY_PRIVATE_KEY`. Optionally set `AMOY_RPC_URL` if the public RPC is slow.
2. Load those variables in your shell, or use Hardhat configuration variables.
3. Deploy:

```bash
npm run deploy:amoy
```

The script refuses any network other than `polygonAmoy` or `localhost`. On Amoy it checks chain id **80002**, prints the contract address, and prints an [Amoy Polygonscan](https://amoy.polygonscan.com/) link.

Copy the address into `backend/.env` as `DATACHAIN_CONTRACT_ADDRESS`. Set `DATACHAIN_PRIVATE_KEY` to the same owner key. This repository does not deploy until you run the command.

PowerShell example:

```powershell
$env:AMOY_RPC_URL = "https://rpc-amoy.polygon.technology"
$env:AMOY_PRIVATE_KEY = "0xYOUR_TESTNET_KEY"
npm run deploy:amoy
```

Never commit a real private key.

## Local Hardhat node

Hardhat defines a `localhost` network at `http://127.0.0.1:8545` (chain id **31337**).

```bash
npx hardhat node
```

In a second terminal:

```bash
npm run deploy:local
```

The script checks chain id **31337** and prints the contract address, deployer, and owner. For backend recording against this node, set `POLYGON_RPC_URL=http://127.0.0.1:8545`, `POLYGON_CHAIN_ID=31337`, the printed address, and the private key of the Hardhat account that deployed the contract. Stopping the node wipes the chain. Polygonscan will not list local transactions.

## Contract interface

| Function | Access | Purpose |
| --- | --- | --- |
| `anchorSegment` | Owner only | Store camera id, start, end, CID, and segment hash. A second write for the same camera and start time reverts. |
| `getSegment` | Public view | Return the stored anchor, or revert if none exists. |
| `anchorKey` | Public pure | Derive the mapping key from camera id and start time. |

## Layout

| Path | Purpose |
| --- | --- |
| `contracts/Datachain.sol` | Solidity source |
| `test/Datachain.ts` | Contract tests |
| `scripts/deploy.ts` | Polygon Amoy or local Hardhat deploy |
| `hardhat.config.ts` | Compiler and `polygonAmoy` network |
| `.env.example` | `AMOY_RPC_URL` default and `AMOY_PRIVATE_KEY` placeholder |

## Dependency audits

```bash
npm audit
```

Avoid `npm audit fix --force` unless you accept breaking toolchain upgrades.
