# CI and releases

## Pull requests

`.tekton/pull-request.yaml` defines the Konflux Pipelines as Code run for PRs
against `main`. It runs `make test` and `make verify`. A separate
`.tekton/sdist-pr.yaml` run builds, install-tests, and uploads the PR candidate.
The unit task fetches dependencies before running tests with
uv offline and without provider credentials. The tests use offline fixtures;
uv offline mode does not enforce network isolation for arbitrary subprocesses.
If network isolation is required, configure and verify tenant egress controls
that still allow loopback tests. No PR task publishes to PyPI.

A Konflux maintainer must register this repository for Pipelines as Code and
verify that a PR triggers the run before making the check required.

## Test a PR sdist

Konflux builds and install-tests the sdist from the exact PR commit, then
uploads that same archive to Quay as a single-file OCI artifact. For a
pre-merge test in sandbox or OLS, pull it by its immutable OCI digest with
ORAS and install the extracted `.tar.gz`. The OCI reference is not a pip URL.
Use the candidate only for testing; shipped dependencies use the versioned
PyPI sdist URL and SHA-256.

Copy the OCI digest from the `Tested PR sdist` line in the candidate run's
logs. Confirm the SHA in that line matches the PR commit you want to test.
Then run from the sandbox or OLS checkout after setting up its test environment:

```bash
artifact_dir=$(mktemp -d)
oras pull --output "$artifact_dir" \
  'quay.io/openshift-lightspeed/ols-operator-artifacts@sha256:<candidate-digest>'
uv pip install --reinstall "$artifact_dir"/lightspeed_agent_base-*.tar.gz
```

Run the downstream tests in that same environment. If the test harness builds
its own image or syncs dependencies before testing, pass the downloaded tarball
through that harness's dependency override instead; otherwise it may reinstall
the released version.

## Publish a release

Run from a trusted checkout with Python 3.12+, uv, and an authenticated GitHub
CLI. `origin` must be the upstream repository or a writable GitHub fork:

```bash
make publish                 # next patch after the highest stable PyPI release
make publish VERSION=0.2.0   # optional explicit stable version
```

The command opens a version-bump PR updating `pyproject.toml` and `uv.lock`. It does not change your checkout
or bypass review. Merging the bump does not publish. Test one Konflux Quay sdist
for the release version in both Service and Sandbox. Then run the **Publish
verified Quay sdist** workflow on `main`, supplying its immutable Quay reference
and the tested sdist SHA-256. The workflow checks the archive hash, name, and
version, then uploads the same bytes to PyPI without rebuilding.

Configure the PyPI project’s Trusted Publisher for
`openshift/lightspeed-agent-base`, workflow `publish.yaml`, environment `pypi`.
Restrict that GitHub environment to `main` and configure the required release
reviewers. The verification job has read-only repository access; only the publish job
can request an OIDC token. It does not create a GitHub tag or Release.
Verify the published sdist’s SHA-256 against the tested archive before updating
consumer pins. PyPI release files cannot be overwritten.

For an authorized manual upload of an already verified sdist:

```bash
make publish-pypi SDIST=/absolute/path/to/lightspeed_agent_base-X.Y.Z.tar.gz
make publish-pypi-from-quay OCI_REF='quay.io/<repository>@sha256:<oci-digest>' SDIST_SHA256='<tested-sdist-hash>'
```

Substitute real values before running the commands. Both targets upload only
one sdist and prompt for a PyPI API token if one is not already configured.
Consumers adopt the release in separate PRs: pin the PyPI version and use the
matching PyPI sdist URL and SHA-256 for hermetic builds. A plain install
includes the SDKs for all supported providers.
