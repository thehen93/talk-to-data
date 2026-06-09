from pydantic import BaseModel


class CurrentUser(BaseModel):
    user_id: int
    username: str


# Hardcoded for now — swap this function body for JWT decoding when auth is added.
# The signature and the rest of the app stay identical.
async def get_current_user() -> CurrentUser:
    return CurrentUser(user_id=3, username="carl")
