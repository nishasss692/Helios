# Contributing

## Branching
`main` is protected: PRs only, CI green, one review (two for `core/contracts/` and `data/snapshots/`).
Branch names: `feat/a-dbm-ensemble`, `feat/b-verifier-provenance`, `fix/...`, `docs/...`.

## Before opening a PR
`make lint && make test`, fill in the PR template, keep the PR to one feature.

## Changing a contract
1. Open an issue/PR describing the change. 2. Bump `CONTRACT_VERSION`. 3. Update `docs/CONTRACTS.md`.
4. Regenerate `data/snapshots/` fixtures. 5. Both people approve.

## Definition of done
Works in offline snapshot mode, has tests, honours `as_of`, heuristics documented.
