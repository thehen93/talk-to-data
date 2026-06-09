from backend.pipeline.nlidb import UserContext

# ── Hardcoded user contexts for local development/testing ─────────────────────
# Mirrors the dummy data inserted in the database.
# Usage:
#   from backend.pipeline.dev_users import get_user_context, ACTIVE_USER
#   ctx = get_user_context(4)          # specific user
#   ctx = ACTIVE_USER                  # quick default

DEV_USERS: dict[int, UserContext] = {
    # ── Coaches ───────────────────────────────────────────────────────────────
    2: {
        "user_id": 2,
        "role": "coach",
        "team_id": 1,
        "first_name": "Lars",       # Lars Eriksson — RIG coach
    },
    3: {
        "user_id": 3,
        "role": "coach",
        "team_id": 2,
        "first_name": "Maria",      # Maria Lindgren — Eurocenter coach
    },
    # ── RIG athletes (team_id=1) ──────────────────────────────────────────────
    4: {
        "user_id": 4,
        "role": "athlete",
        "team_id": 1,
        "first_name": "Romina",     # Romina Olyaee
    },
    5: {
        "user_id": 5,
        "role": "athlete",
        "team_id": 1,
        "first_name": "Erik",       # Erik Lindqvist
    },
    6: {
        "user_id": 6,
        "role": "athlete",
        "team_id": 1,
        "first_name": "Marcus",     # Marcus Bergström
    },
    7: {
        "user_id": 7,
        "role": "athlete",
        "team_id": 1,
        "first_name": "Sofia",      # Sofia Nilsson
    },
    8: {
        "user_id": 8,
        "role": "athlete",
        "team_id": 1,
        "first_name": "Anton",      # Anton Svensson
    },
    # ── Eurocenter athletes (team_id=2) ───────────────────────────────────────
    9: {
        "user_id": 9,
        "role": "athlete",
        "team_id": 2,
        "first_name": "Fiona",      # Fiona Hallberg
    },
    10: {
        "user_id": 10,
        "role": "athlete",
        "team_id": 2,
        "first_name": "Maja",       # Maja Karlsson
    },
    11: {
        "user_id": 11,
        "role": "athlete",
        "team_id": 2,
        "first_name": "Oscar",      # Oscar Johansson
    },
    12: {
        "user_id": 12,
        "role": "athlete",
        "team_id": 2,
        "first_name": "Linnea",     # Linnea Andersson
    },
    13: {
        "user_id": 13,
        "role": "athlete",
        "team_id": 2,
        "first_name": "Viktor",     # Viktor Pettersson
    },
}


def get_user_context(user_id: int) -> UserContext:
    if user_id not in DEV_USERS:
        raise KeyError(f"No dev user with user_id={user_id}. Available: {list(DEV_USERS)}")
    return DEV_USERS[user_id]


# Change this to quickly switch which user you're testing as
ACTIVE_USER: UserContext = DEV_USERS[4]  # Romina Olyaee (athlete, RIG)
