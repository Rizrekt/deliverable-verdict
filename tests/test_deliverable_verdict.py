import hashlib
import json
import pytest
from gltest.direct import VMContext, deploy_contract, create_address


def make_pr_dict(
    number=3,
    title="Fix issue #7",
    body="Closes #7 properly",
    state="open",
    merged=False,
    changed_files=2,
    additions=50,
    deletions=10,
    repo_full_name="owner/repo",
    head_sha="abcdef123456",
    author="bob-dev",
):
    return {
        "number": number,
        "title": title,
        "body": body,
        "state": state,
        "merged": merged,
        "changed_files": changed_files,
        "additions": additions,
        "deletions": deletions,
        "base": {"repo": {"full_name": repo_full_name}},
        "head": {"sha": head_sha},
        "user": {"login": author},
    }


def make_files_list(patch="@@ -1 +1 @@"):
    return [{"filename": "main.py", "status": "modified", "patch": patch}]


def setup_claimed_bounty(
    vm,
    contract,
    bounty_id="b1",
    sponsor_name="alice",
    contributor_name="bob",
    issue_number=7,
    repo="owner/repo",
    pr_number=3,
    spec_text="build feature X",
    github_login="bob-dev",
):
    alice = create_address(sponsor_name)
    bob = create_address(contributor_name)
    vm.sender = alice
    contract.create_bounty(bounty_id, repo, issue_number, spec_text)
    vm.sender = bob
    contract.claim(bounty_id, pr_number, github_login)
    return alice, bob


def test_create_and_get_fields():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice = create_address("alice")
        vm.sender = alice
        spec = "complete specification text"
        contract.create_bounty("b1", "owner/repo", 7, spec)
        bounty = contract.get_bounty("b1")

        assert bounty["sponsor"] == str(alice)
        assert bounty["repo"] == "owner/repo"
        assert bounty["issue_number"] == 7
        assert bounty["status"] == "open"
        assert bounty["spec_hash"] == hashlib.sha256(spec.encode("utf-8")).hexdigest()


def test_duplicate_id_rejected():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        vm.sender = create_address("alice")
        contract.create_bounty("b1", "owner/repo", 7, "spec text")
        with pytest.raises(Exception):
            contract.create_bounty("b1", "owner/repo", 8, "another spec")


def test_bad_repo_rejected():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        vm.sender = create_address("alice")
        with pytest.raises(Exception):
            contract.create_bounty("b1", "badrepo", 7, "spec text")


def test_empty_spec_rejected():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        vm.sender = create_address("alice")
        with pytest.raises(Exception):
            contract.create_bounty("b1", "owner/repo", 7, "")


def test_claim_ok():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)
        bounty = contract.get_bounty("b1")
        assert bounty["status"] == "claimed"
        assert bounty["contributor"] == str(bob)
        assert bounty["pr_number"] == 3


def test_claim_by_sponsor_rejected():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice = create_address("alice")
        vm.sender = alice
        contract.create_bounty("b1", "owner/repo", 7, "spec text")
        with pytest.raises(Exception):
            contract.claim("b1", 3, "bob-dev")


def test_claim_unknown_bounty_rejected():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        vm.sender = create_address("bob")
        with pytest.raises(Exception):
            contract.claim("missing", 3, "bob-dev")


def test_resolve_delivered_and_reputation():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(make_pr_dict())})
        vm.mock_llm(r".*", json.dumps(json.dumps({"verdict": "delivered", "rationale": "complete and verified"})))

        contract.resolve("b1")
        bounty = contract.get_bounty("b1")
        assert bounty["verdict"] == "delivered"
        assert bounty["status"] == "resolved"
        assert contract.get_reputation(bob) == 10
        assert contract.get_reputation(alice) == 2


def test_resolve_partial():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(make_pr_dict())})
        vm.mock_llm(r".*", json.dumps(json.dumps({"verdict": "partial", "rationale": "partial deliverable"})))

        contract.resolve("b1")
        assert contract.get_bounty("b1")["verdict"] == "partial"
        assert contract.get_reputation(bob) == 4
        assert contract.get_reputation(alice) == 0


def test_resolve_not_delivered_via_llm():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(make_pr_dict())})
        vm.mock_llm(r".*", json.dumps(json.dumps({"verdict": "not_delivered", "rationale": "incorrect implementation"})))

        contract.resolve("b1")
        assert contract.get_bounty("b1")["verdict"] == "not_delivered"
        assert contract.get_reputation(bob) == -5


def test_binding_failure_no_issue_not_merged():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        pr = make_pr_dict(title="Refactor core", body="Unrelated work", merged=False)
        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(pr)})

        contract.resolve("b1")
        bounty = contract.get_bounty("b1")
        assert bounty["verdict"] == "not_delivered"
        assert contract.get_reputation(bob) == -5


def test_wrong_base_repo_not_delivered():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        pr = make_pr_dict(repo_full_name="other/repo")
        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(pr)})

        contract.resolve("b1")
        assert contract.get_bounty("b1")["verdict"] == "not_delivered"
        assert contract.get_reputation(bob) == -5


def test_api_403_insufficient_evidence_and_retry():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        vm.mock_web(r"pulls/3/files", {"status": 403, "body": json.dumps({"message": "Rate limit exceeded"})})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 403, "body": json.dumps({"message": "Rate limit exceeded"})})

        contract.resolve("b1")
        bounty = contract.get_bounty("b1")
        assert bounty["verdict"] == "insufficient_evidence"
        assert bounty["status"] == "claimed"

        vm.clear_mocks()
        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(make_pr_dict())})
        vm.mock_llm(r".*", json.dumps(json.dumps({"verdict": "delivered", "rationale": "retry success"})))

        contract.resolve("b1")
        assert contract.get_bounty("b1")["verdict"] == "delivered"
        assert contract.get_bounty("b1")["status"] == "resolved"


def test_resolve_before_claim_rejected():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice = create_address("alice")
        vm.sender = alice
        contract.create_bounty("b1", "owner/repo", 7, "spec")
        with pytest.raises(Exception):
            contract.resolve("b1")


def test_challenge_unchanged_penalty_and_final():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(make_pr_dict())})
        vm.mock_llm(r".*", json.dumps(json.dumps({"verdict": "delivered", "rationale": "ok"})))
        contract.resolve("b1")

        initial_sponsor_rep = contract.get_reputation(alice)
        vm.sender = alice
        contract.challenge("b1")

        bounty = contract.get_bounty("b1")
        assert bounty["status"] == "final"
        assert bounty["verdict"] == "delivered"
        assert contract.get_reputation(alice) == initial_sponsor_rep - 2


def test_challenge_changed_verdict_delta():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(make_pr_dict())})
        vm.mock_llm(r".*", json.dumps(json.dumps({"verdict": "delivered", "rationale": "first pass"})))
        contract.resolve("b1")
        assert contract.get_reputation(bob) == 10

        vm.clear_mocks()
        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(make_pr_dict())})
        vm.mock_llm(r".*", json.dumps(json.dumps({"verdict": "not_delivered", "rationale": "re-judged as incomplete"})))
        vm.sender = alice
        contract.challenge("b1")

        bounty = contract.get_bounty("b1")
        assert bounty["status"] == "final"
        assert bounty["verdict"] == "not_delivered"
        assert contract.get_reputation(bob) == -5


def test_second_challenge_rejected():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(make_pr_dict())})
        vm.mock_llm(r".*", json.dumps(json.dumps({"verdict": "delivered", "rationale": "pass"})))
        contract.resolve("b1")

        vm.sender = alice
        contract.challenge("b1")

        with pytest.raises(Exception):
            contract.challenge("b1")


def test_get_reputation_default_zero():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        charlie = create_address("charlie")
        assert contract.get_reputation(charlie) == 0


def test_patch_and_body_reach_llm_prompt():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        files = [{"filename": "main.py", "status": "modified", "patch": "@@ -1 +1 @@ PATCH_MARKER_XYZ"}]
        pr = make_pr_dict(body="Closes #7 BODY_MARKER_XYZ")
        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(files)})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(pr)})
        vm.mock_llm(r"(?s)BODY_MARKER_XYZ.*PATCH_MARKER_XYZ", json.dumps(json.dumps({"verdict": "delivered", "rationale": "verified markers"})))

        contract.resolve("b1")
        bounty = contract.get_bounty("b1")
        assert bounty["verdict"] == "delivered"


def test_issue_70_does_not_satisfy_issue_7():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        pr = make_pr_dict(title="Fix issue #70", body="Closes #70", merged=False)
        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(pr)})

        contract.resolve("b1")
        bounty = contract.get_bounty("b1")
        assert bounty["verdict"] == "not_delivered"
        assert contract.get_reputation(bob) == -5


def test_merged_without_issue_link_not_delivered():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        pr = make_pr_dict(title="Refactor core", body="Unrelated work", merged=True)
        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(pr)})

        contract.resolve("b1")
        bounty = contract.get_bounty("b1")
        assert bounty["verdict"] == "not_delivered"


def test_wrong_pr_author_not_delivered():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        pr = make_pr_dict(author="someone-else")
        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(pr)})

        contract.resolve("b1")
        bounty = contract.get_bounty("b1")
        assert bounty["verdict"] == "not_delivered"


def test_same_pr_cannot_claim_two_bounties():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        charlie = create_address("charlie")
        vm.sender = alice
        contract.create_bounty("b2", "owner/repo", 8, "spec text 2")
        vm.sender = charlie
        with pytest.raises(Exception):
            contract.claim("b2", 3, "charlie-dev")


def test_challenge_insufficient_does_not_consume():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(make_pr_dict())})
        vm.mock_llm(r".*", json.dumps(json.dumps({"verdict": "delivered", "rationale": "first pass ok"})))
        contract.resolve("b1")
        assert contract.get_bounty("b1")["status"] == "resolved"
        assert contract.get_bounty("b1")["verdict"] == "delivered"

        vm.clear_mocks()
        vm.mock_web(r"pulls/3/files", {"status": 403, "body": json.dumps({"message": "Rate limit exceeded"})})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 403, "body": json.dumps({"message": "Rate limit exceeded"})})
        vm.sender = alice
        contract.challenge("b1")

        bounty = contract.get_bounty("b1")
        assert bounty["status"] == "resolved"
        assert bounty["verdict"] == "delivered"
        assert bounty.get("challenge_rounds", 0) == 0

        vm.clear_mocks()
        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(make_pr_dict())})
        vm.mock_llm(r".*", json.dumps(json.dumps({"verdict": "delivered", "rationale": "second pass ok"})))
        vm.sender = alice
        contract.challenge("b1")

        bounty = contract.get_bounty("b1")
        assert bounty["status"] == "final"
        assert bounty["verdict"] == "delivered"
        assert bounty["challenge_rounds"] == 1


def test_challenge_flip_corrects_sponsor_reputation():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(make_pr_dict())})
        vm.mock_llm(r".*", json.dumps(json.dumps({"verdict": "delivered", "rationale": "first pass"})))
        contract.resolve("b1")
        assert contract.get_reputation(alice) == 2
        assert contract.get_reputation(bob) == 10

        vm.clear_mocks()
        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(make_pr_dict())})
        vm.mock_llm(r".*", json.dumps(json.dumps({"verdict": "not_delivered", "rationale": "re-judged incomplete"})))
        vm.sender = alice
        contract.challenge("b1")

        assert contract.get_reputation(alice) == 0
        assert contract.get_reputation(bob) == -5


def test_changed_files_over_100_insufficient():
    vm = VMContext()
    with vm.activate():
        contract = deploy_contract("contracts/deliverable_verdict.py", vm)
        alice, bob = setup_claimed_bounty(vm, contract)

        pr = make_pr_dict(changed_files=101)
        vm.mock_web(r"pulls/3/files", {"status": 200, "body": json.dumps(make_files_list())})
        vm.mock_web(r"api\.github\.com/repos/owner/repo/pulls/3$", {"status": 200, "body": json.dumps(pr)})

        contract.resolve("b1")
        bounty = contract.get_bounty("b1")
        assert bounty["verdict"] == "insufficient_evidence"
        assert bounty["status"] == "claimed"