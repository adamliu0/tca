import unittest
from dataclasses import dataclass

from tca.song_reward import (
    DEFAULT_COST,
    MANAGED,
    MISSING,
    NEEDS_LINK,
    NOT_AFFILIATE,
    TWITCH_PROBLEM,
    UNMANAGED,
    classify_rewards,
    reward_problem,
)
from tca.status import AppStatus
from tca.updates import RELEASES_PAGE, UpdateChecker, newer_release, parse_version


@dataclass
class _Reward:
    id: str
    title: str
    cost: int


class RewardCheckTests(unittest.TestCase):
    def test_a_reward_tca_made_can_be_refunded(self) -> None:
        reward = _Reward("r1", "Spotify Song Request", 750)
        check = classify_rewards([reward, _Reward("r2", "Hydrate", 100)], [reward])
        self.assertEqual((check.state, check.detail, check.cost, check.reward_id), ("managed", MANAGED, 750, "r1"))

    def test_a_reward_made_on_twitch_cannot_be_refunded(self) -> None:
        check = classify_rewards([_Reward("r1", "spotify  song request", 300)], [])
        self.assertEqual((check.state, check.detail, check.cost, check.reward_id), ("unmanaged", UNMANAGED, 300, None))

    def test_no_reward_suggests_the_default_cost(self) -> None:
        check = classify_rewards([_Reward("r2", "Hydrate", 100)], [])
        self.assertEqual((check.state, check.detail, check.cost), ("missing", MISSING, DEFAULT_COST))

    def test_twitch_errors_explain_what_to_do(self) -> None:
        self.assertEqual(reward_problem(403, "The broadcaster must be a partner or affiliate").detail, NOT_AFFILIATE)
        self.assertEqual(reward_problem(401, "Invalid OAuth token").detail, NEEDS_LINK)
        self.assertEqual(reward_problem(403, "Missing scope").detail, NEEDS_LINK)
        self.assertEqual(reward_problem(400, "CREATE_CUSTOM_REWARD_DUPLICATE_REWARD").state, "unmanaged")
        self.assertEqual(reward_problem(500, "").detail, TWITCH_PROBLEM)


class UpdateCheckTests(unittest.TestCase):
    def test_versions_compare_as_numbers(self) -> None:
        self.assertEqual(parse_version("v1.10.0"), (1, 10))
        self.assertGreater(parse_version("1.10"), parse_version("1.9.3"))
        self.assertEqual(parse_version("1.2"), parse_version("v1.2.0"))
        self.assertIsNone(parse_version("nightly"))
        self.assertIsNone(parse_version(None))

    def test_only_a_newer_full_release_is_offered(self) -> None:
        page = "https://github.com/adamliu0/tca/releases/tag/v1.2.0"
        release = {"tag_name": "v1.2.0", "html_url": page}
        self.assertEqual(newer_release(release, "1.1.0"), ("1.2.0", page))
        self.assertIsNone(newer_release(release, "1.2.0"))
        self.assertIsNone(newer_release(release, "1.3"))
        self.assertIsNone(newer_release({**release, "prerelease": True}, "1.1.0"))
        self.assertIsNone(newer_release({**release, "draft": True}, "1.1.0"))
        self.assertIsNone(newer_release({"message": "Not Found"}, "1.1.0"))
        self.assertIsNone(newer_release(None, "1.1.0"))

    def test_a_link_off_github_falls_back_to_the_releases_page(self) -> None:
        release = {"tag_name": "v2.0.0", "html_url": "https://example.com/tca.exe"}
        self.assertEqual(newer_release(release, "1.1.0"), ("2.0.0", RELEASES_PAGE))

    def test_the_checker_tells_the_window(self) -> None:
        status = AppStatus()
        page = "https://github.com/adamliu0/tca/releases/tag/v1.2.0"
        checker = UpdateChecker(status, current="1.1.0", fetch=lambda: {"tag_name": "v1.2.0", "html_url": page})
        checker.check()
        snapshot = status.snapshot()
        self.assertEqual((snapshot.update_version, snapshot.update_url), ("1.2.0", page))

    def test_no_answer_changes_nothing(self) -> None:
        status = AppStatus()
        UpdateChecker(status, current="1.1.0", fetch=lambda: None).check()
        self.assertEqual(status.snapshot().update_version, "")


if __name__ == "__main__":
    unittest.main()
