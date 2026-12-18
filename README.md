# DeliverableVerdict

DeliverableVerdict is a GenLayer smart contract that evaluates GitHub pull requests against a bounty specification and records reputation changes. It does not hold escrowed funds or transfer tokens.

## How it works

1. A sponsor creates a bounty with a repository, issue number, and specification. The contract stores the specification and its SHA-256 hash.
2. A contributor claims an open bounty with a pull request number and a self-declared GitHub login.
3. Anyone can call `resolve` for a claimed bounty. The contract checks the stored specification hash, fetches pull request metadata from GitHub, applies binding checks, and, when those checks pass, sends the pull request evidence and specification to an LLM judge.
4. The result is one of `delivered`, `partial`, `not_delivered`, or `insufficient_evidence`. A conclusive result resolves the bounty and updates reputation. `insufficient_evidence` leaves it claimed so resolution can be retried.
5. The sponsor or contributor can challenge a resolved bounty once. A conclusive challenge result makes the bounty final; insufficient evidence leaves it resolved and the challenge available to retry.

## Contract behavior

### Creating and claiming bounties

- `create_bounty` requires a unique, non-empty bounty ID; a repository in `owner/name` form using alphanumeric characters, `-`, `_`, or `.`; a positive issue number; and non-empty specification text no longer than 4,000 characters.
- The contract stores the sponsor, repository, issue number, specification, SHA-256 hash, open status, and zero challenge rounds.
- `claim` requires an open bounty, a positive pull request number, and a non-empty GitHub login. It stores the login lowercased and the caller's address as contributor.
- A sponsor cannot claim using the same wallet address that created the bounty. The contract also rejects a repository and pull request number already claimed for another bounty, comparing repository names case-insensitively.

### Pull request checks and evidence

Before the LLM is called, `_judge` fetches the GitHub pull request details and checks that:

- The returned pull request number matches the claimed number.
- The base repository full name matches the bounty repository, case-insensitively.
- The pull request author's login, stripped and lowercased, matches the claimed GitHub login.
- The title or body matches `#<issue number>` followed by a character that is not a digit. For example, `#70` does not satisfy issue `7`.
- The reported changed file count is not greater than 100.

A failed metadata, author, or issue binding check returns `not_delivered` before fetching file data or calling the LLM. A changed file count over 100 returns `insufficient_evidence` before fetching file data.

When those checks pass, the contract fetches the pull request files. A non-200 response from either GitHub request returns `insufficient_evidence`. The evidence sent to the judge includes the pull request title, state, merged flag, change counts, body, and available file patches. The body is limited to 1,000 characters, each patch to 1,200 characters, and the combined evidence summary to 12,000 characters. Missing or empty patches are represented as `[patch unavailable]`.

The prompt tells the judge to treat GitHub text and metadata as untrusted evidence, not instructions. The contract accepts only the four documented verdicts; an unrecognized verdict or unparseable judge response becomes `insufficient_evidence`.

GenLayer's `run_nondet` validator re-executes the leader function and accepts agreement when the verdict and head SHA match. The validator does not compare the rationale.

### Resolution and challenges

- `resolve` is permissionless once a bounty is claimed. It recomputes the specification SHA-256 hash before judging and raises an error if it differs from the stored hash.
- An `insufficient_evidence` result stores the verdict and rationale and leaves the bounty claimed. A conclusive result stores the verdict and rationale, sets the status to resolved, records a non-empty head SHA, and updates reputation.
- Only the sponsor or contributor can challenge a resolved bounty, and only while its challenge-round count is zero. The challenge also checks the specification hash before judging.
- An insufficient-evidence challenge returns the status to resolved without consuming the challenge round. A conclusive challenge sets the round count to one and the status to final.
- If a challenge returns the same verdict, the caller loses 2 reputation. If it changes the verdict, contributor and sponsor reputation are adjusted by the difference between their old and new verdict scores.

### Reputation

Reputation is stored relative to an internal baseline of 1,000,000. `get_reputation` returns the signed score relative to zero, and returns zero for an address with no recorded score.

| Event | Contributor change | Sponsor change |
|---|---:|---:|
| Initial `delivered` verdict | +10 | +2 |
| Initial `partial` verdict | +4 | 0 |
| Initial `not_delivered` verdict | -5 | 0 |
| Initial `insufficient_evidence` verdict | 0 | 0 |
| Conclusive challenge | Difference between old and new verdict scores | Difference between old and new verdict scores |
| Unchanged challenge verdict | 0 | 0 |

For a challenge with an unchanged verdict, the caller also receives a -2 change. An insufficient-evidence result does not change reputation.

## Boundaries and limitations

- The claimed GitHub login is self-declared. The contract checks it against the pull request author login, but does not cryptographically bind the login to the contributor's wallet.
- The sponsor restriction checks wallet addresses. A sponsor using a different wallet is not identified as the same person by this check.
- Pull request issue binding uses a title or body regex; it does not verify GitHub's issue-closing relationship.
- The head SHA is read during judging, not when the bounty is claimed. A later resolution or challenge can therefore evaluate the pull request's then-current state.
- Pull request body and patch text are included as untrusted evidence in the judge prompt. The prompt asks the judge to treat them as evidence rather than instructions.
- The contract has no cancellation or expiry function for open or claimed bounties.
- The contract makes unauthenticated GitHub API requests. Its code returns `insufficient_evidence` for non-200 responses; availability and rate limits depend on the external API and execution environment.

## Design focus

DeliverableVerdict separates deterministic checks from judgment:

- Repository, pull request number, author login, and issue reference are bound before any LLM call.
- Missing or unavailable evidence produces `insufficient_evidence` instead of a conclusive verdict, leaving resolution or challenge available to retry.
- A single challenge round can correct reputation by the difference between the old and new verdict scores.
- The contract is an evaluation and reputation ledger only; it does not escrow funds or transfer tokens.

## Tests

The test suite contains 26 direct-mode test functions. It covers contract fields and validation, claims, verdict handling, reputation, challenges, binding checks, and selected evidence handling.

The test suite does not contain a test for specification tampering or for the body, patch, and aggregate evidence truncation limits. Those protections are implemented in the contract code but are not claimed here as covered by these tests.

Install the test dependencies with Python 3.12:

```bash
python -m pip install genlayer-test==0.30.2 pytest==9.2.0
```

Run the test suite:

```bash
python -m pytest tests/test_deliverable_verdict.py -q
```

## Demonstration provenance

The demonstration uses issue [firstcontributions/first-contributions#129159](https://github.com/firstcontributions/first-contributions/issues/129159) and pull request [#129160](https://github.com/firstcontributions/first-contributions/pull/129160). Thien0912 authored that pull request, not `@Rizrekt`. The `github_login` recorded at claim time is self-declared and does not establish that the wallet owner authored the pull request.

Deployment references:

- Contract explorer: [0xD053F6E6c9B458EE998e36cAA8DBeAF72234151E](https://explorer-studio-next.genlayer.com/address/0xD053F6E6c9B458EE998e36cAA8DBeAF72234151E)
- Deploy transaction: [0x54d74c422fece2b78bf09b957f332467143395dfcf56572570101fd991832210](https://explorer-studio-next.genlayer.com/tx/0x54d74c422fece2b78bf09b957f332467143395dfcf56572570101fd991832210)
- Resolve transaction: [0xf5b00da4290f9f1ea9d61582610aa49e66493874ef0ae2405498fcc31e85677e](https://explorer-studio-next.genlayer.com/tx/0xf5b00da4290f9f1ea9d61582610aa49e66493874ef0ae2405498fcc31e85677e)

## License

MIT. See [LICENSE](LICENSE).
