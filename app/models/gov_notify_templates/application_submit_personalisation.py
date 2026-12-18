"""Pydantic models for email personalisation data."""

from pydantic import BaseModel, ConfigDict, Field


class NotifyApplicationSubmitTemplatePersonalisation(BaseModel):
    """
    Application data formatted to fill in GovNotify email template for submission confirmation.

    All fields are strings as required by the "Application submission" email template viewable in the LAA Inquests team in GovNotify.
    See the template page in Confluence for details on default values.
    """

    model_config = ConfigDict(extra="forbid")

    laa_reference: str = Field(description="Application LAA reference number")
    application_submitted_at: str = Field(
        description="Date and time when the application was submitted"
    )
    client_first_name: str = Field(description="Client's first name")
    client_last_name: str = Field(description="Client's last name")
    provider_name: str = Field(description="Firm name")
    office_address: str = Field(description="Office address")
    office_number: str = Field(description="Account number")
    client_last_name_at_birth: str = Field(
        default="Not provided", description="Client's last name at birth"
    )
    client_date_of_birth: str = Field(description="Client's date of birth")
    ni_number: str = Field(
        default="Not provided", description="Client's National Insurance number"
    )
    previously_applied_for_la: str = Field(
        description="Whether client has applied previously (Yes/No/Don't know)"
    )
    previous_la_reference: str = Field(
        default="Not provided", description="Previous application reference number"
    )
    home_address: str = Field(
        default="No fixed abode", description="Client's home address"
    )
    correspondence_address: str = Field(description="Correspondence address")
    care_of_recipient: str = Field(description="Correspondence recipient")
    relationship: str = Field(description="Client's relationship to deceased")
    matter_type: str = Field(description="Matter type")
    deceased_first_name: str = Field(description="Deceased person's first name")
    deceased_last_name: str = Field(description="Deceased person's last name")
    date_of_birth: str = Field(description="Deceased person's date of birth")
    date_of_death: str = Field(description="Deceased person's date of death")
    coroners_reference: str = Field(
        default="Not provided", description="Coroner's reference number"
    )
    other_la_applications: str = Field(
        description="Whether there are other applications linked to the deceased person (Yes/No/Don't know)",
    )
    other_la_applications_details: str = Field(
        description="Details of any inquests being held alongside"
    )
    public_authority: str = Field(
        description="Public authorities listed as interested parties"
    )
    file_name: str = Field(default="Not provided", description="Uploaded file names")
