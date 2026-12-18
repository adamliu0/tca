"""The Spotify Song Request reward.

Twitch only lets an app refund redemptions of a reward that the same app
created. A reward made on the Twitch dashboard still queues songs, but its
points cannot be given back.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from tca.song_request import is_song_request_reward

REWARD_TITLE = "Spotify Song Request"
REWARD_PROMPT = "Paste a Spotify song link, such as https://open.spotify.com/track/..."
DEFAULT_COST = 500
MANAGE_SCOPE = "channel:manage:redemptions"
REFUNDED = " Your points were refunded."

NEEDS_LINK = "Link Twitch again so TCA can refund song requests that fail."
MANAGED = "Refunds are on. A request that cannot be queued gives the points back."
UNMANAGED = (
    "Refunds are off because this reward was made on Twitch. "
    "Delete it on Twitch, then use Create reward so TCA can refund failed requests."
)
MISSING = "There is no Spotify Song Request reward yet. Create one here so failed requests are refunded."
NOT_AFFILIATE = "Channel points need Twitch Affiliate or Partner, so song requests are off."
TWITCH_PROBLEM = "Twitch did not answer about the song request reward. Try again later."


class _Reward(Protocol):
    id: str
    title: str
    cost: int


@dataclass(frozen=True)
class RewardCheck:
    """``state`` is managed, unmanaged, missing, needs_link, unavailable, or error."""

    state: str
    detail: str
    cost: int = 0
    reward_id: str | None = None


def classify_rewards(every: Iterable[_Reward], manageable: Iterable[_Reward]) -> RewardCheck:
    mine = next((reward for reward in manageable if is_song_request_reward(reward.title)), None)
    if mine is not None:
        return RewardCheck("managed", MANAGED, cost=mine.cost, reward_id=mine.id)
    theirs = next((reward for reward in every if is_song_request_reward(reward.title)), None)
    if theirs is not None:
        return RewardCheck("unmanaged", UNMANAGED, cost=theirs.cost)
    return RewardCheck("missing", MISSING, cost=DEFAULT_COST)


def reward_problem(status: int, message: str) -> RewardCheck:
    text = message.casefold()
    if status == 403 and ("partner" in text or "affiliate" in text):
        return RewardCheck("unavailable", NOT_AFFILIATE)
    if status in {401, 403}:
        return RewardCheck("needs_link", NEEDS_LINK)
    if status == 400 and "duplicate" in text:
        return RewardCheck("unmanaged", UNMANAGED)
    return RewardCheck("error", TWITCH_PROBLEM)
