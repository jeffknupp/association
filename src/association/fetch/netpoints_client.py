"""Client for ESPN Analytics' per-DATE NetPoints files (player_box/team_box
for every game played on a given date, in one request).

Unlike net_points_player/net_points_team's flat season files (a fully public
S3 bucket, no auth needed - see endpoints.py), this bucket rejects unsigned
requests with 403 AccessDenied (confirmed live). The espnanalytics.com site
itself gets around this by exchanging a public AWS Cognito "unauthenticated
identity" pool ID - embedded in its own client-side JS, the standard way
anonymous browsers are meant to use these pools - for temporary, SigV4-
signing AWS credentials, then makes a normal S3 GetObject call. This
replicates exactly that flow: the same two Cognito API calls any visitor's
browser makes, followed by a read-only S3 GetObject.
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Any

import boto3
from botocore.exceptions import ClientError

from .client import Fetched

log: logging.Logger = logging.getLogger("association.fetch.netpoints_client")

REGION = "us-east-1"
IDENTITY_POOL_ID = "us-east-1:7b073343-561b-4a8f-bf2a-765958c3aaaa"
BUCKET = "espnsportsanalytics.com"
# botocore raises a conditional request the bucket answers 304 as an error of this code.
NOT_MODIFIED = "304"


class NetPointsDailyClient:
    """Reader for per-game NetPoints, which live in a private S3 prefix.

    Access needs a Cognito credential exchange - unauthenticated in the sense that
    credentials are issued to anyone who asks, with no account - so the client is
    built lazily and only when a date is actually fetched.
    """

    def __init__(self) -> None:
        self._s3: Any = None
        # The dates are fetched from a thread pool, so the lazy build below is
        # a race: without this every worker would see None at once and each
        # would run its own Cognito exchange. A built client is safe to share
        # (boto3 clients are thread-safe for calls); building one twice is
        # only wasteful, but it is two extra round trips per pull for nothing.
        self._lock = threading.Lock()

    def _client(self) -> Any:
        # Built lazily (not in __init__) so constructing a Pipeline never makes
        # a network call on its own - only actually fetching a date does.
        with self._lock:
            if self._s3 is None:
                cognito = boto3.client("cognito-identity", region_name=REGION)
                identity_id = cognito.get_id(IdentityPoolId=IDENTITY_POOL_ID)["IdentityId"]
                creds = cognito.get_credentials_for_identity(IdentityId=identity_id)["Credentials"]
                self._s3 = boto3.client(
                    "s3",
                    region_name=REGION,
                    aws_access_key_id=creds["AccessKeyId"],
                    aws_secret_access_key=creds["SecretKey"],
                    aws_session_token=creds["SessionToken"],
                )
        return self._s3

    def get_daily(self, date: str, season_folder: int, version: str | None = None) -> Fetched | None:
        """One date's box file, unless the bucket still holds ``version``.

        date: 'YYYY-MM-DD'. season_folder: the NetPoints (start-year) season
        this date falls in - the bucket is keyed by both. ``Fetched(None,
        None)`` where nothing is published for that date (no games, not yet,
        or before NetPoints' 2018-10-16 data floor); None where the object's
        ``ETag`` is still ``version``.

        .. versionchanged:: 7.0.0
           Takes the version held and returns the version served with the data.
        """
        return self._get(f"NBA/netpts/{season_folder}/{date}.json", version)

    def get_daily_players(self, date: str, season_folder: int, version: str | None = None) -> Fetched | None:
        """One date's per-player, per-action-type NetPoints, as :meth:`get_daily` returns its file.

        A SECOND object for the same date, beside the one :meth:`get_daily`
        reads, and the only place the play-type split exists per game: the
        daily file carries three NetPoints values per player-game (offense,
        defense, total) and the rest of its 57 fields are counting stats, while
        this one is long-format - one row per player per game per action type,
        31 types covering every category the season fingerprint file holds plus
        ten it does not.

        The site loads both to draw one box score, which is how it awards
        "Facilitator" (most net points passing) and "Corner Pocket" (most on
        corner 3s) for a single game.

        .. versionadded:: 2.1.0

        .. versionchanged:: 7.0.0
           Takes the version held and returns the version served with the data.
        """
        return self._get(f"NBA/netpts/{season_folder}/{date}_player.json", version)

    def _get(self, key: str, version: str | None) -> Fetched | None:
        """One object of the bucket: asked for only if it is no longer ``version``.

        The bucket answers a header-only or conditional request (measured
        2026-12-15: 3,882 objects asked in 14 seconds) and refuses a listing,
        so each object is asked for by name with the ``ETag`` held.
        """
        conditional = {"IfNoneMatch": version} if version else {}
        try:
            obj = self._client().get_object(Bucket=BUCKET, Key=key, **conditional)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if code == NOT_MODIFIED:
                return None
            if code in ("NoSuchKey", "AccessDenied"):
                return Fetched(None, None)
            raise
        body = obj["Body"].read()
        return Fetched(json.loads(body) if body else None, obj.get("ETag"))
