"""Pydantic model for application grant email personalisation data."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class NotifyApplicationGrantTemplatePersonalisation(BaseModel):
    """Data required by the Gov Notify application grant template."""

    model_config = ConfigDict(extra="forbid")

    laa_reference: str = Field(description="LAA application reference")
    client_first_name: str = Field(description="Client's first name")
    client_last_name: str = Field(description="Client's last name")
    issue_date: str = Field(description="Certificate issue date")
    certificate_download_link: dict[str, Any] = Field(
        description=(
            "Payload containing the certificate PDF; used as a certificate_download_link placeholder "
        )
    )
