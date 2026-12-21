"""Settings from the environment, with defaults for development on the laptop."""

import os
import pathlib

import pydantic

PACKAGE = pathlib.Path(__file__).resolve().parent
#: The default data folder, next to the code; git ignores it.
DATA = PACKAGE.parent / "data"


class Settings(pydantic.BaseModel):
    """Where the server keeps its data and how the world reaches it."""

    #: The one folder with all data: the database, its backups and the published releases.
    var: pathlib.Path
    #: The folder with `server-key.pem` and `admin-password`.
    keys: pathlib.Path
    #: How phones and the Kindle reach the server, without a slash at the end.
    public_url: str
    #: Where the Kindle's owner gets help: the e-mail address of the giver, and their first name.
    contact: str
    giver: str
    #: Where this code is published, for a link on the help page; "" for no link.
    source_url: str = ""

    @property
    def user_agent(self) -> str:
        """How we introduce ourselves to the data services. They ask for a contact, which is the
        public site; development has none and stays neutral."""
        return "family-dashboard/1.0" + (f" (+{self.public_url})" if self.secure else "")

    @property
    def secure(self) -> bool:
        """Whether people reach the server over HTTPS."""
        return self.public_url.startswith("https://")


def from_environment() -> Settings:
    """The settings of this process, from variables named after them (`JANA_VAR` and so on)."""
    var = pathlib.Path(os.environ.get("JANA_VAR", DATA))
    return Settings(
        var=var,
        keys=pathlib.Path(os.environ.get("JANA_KEYS", var / "keys")),
        public_url=os.environ.get("JANA_PUBLIC_URL", "http://127.0.0.1:8642").rstrip("/"),
        contact=os.environ.get("JANA_CONTACT", "giver@example.org"),
        giver=os.environ.get("JANA_GIVER", ""),
        source_url=os.environ.get("JANA_SOURCE_URL", ""),
    )


settings = from_environment()
