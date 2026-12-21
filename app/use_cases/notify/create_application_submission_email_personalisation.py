"""Use case for building email personalisation data from Application objects."""

from app.models.application.enums import AddressSource, PreviousApplicationAnswer
from app.models.application.index import Address, Application
from app.models.gov_notify_templates.application_submit_personalisation import (
    NotifyApplicationSubmitTemplatePersonalisation,
)
from app.ports.provider_details_port import ProviderDetailsPort

PREVIOUS_APPLICATION_ANSWER_LABELS = {
    PreviousApplicationAnswer.YES: "Yes",
    PreviousApplicationAnswer.NO: "No",
    PreviousApplicationAnswer.DONT_KNOW: "Don't know",
}


def create_application_submission_email_personalisation(
    application: Application, provider_details_port: ProviderDetailsPort
) -> NotifyApplicationSubmitTemplatePersonalisation:
    """
    Build dictionary for populating GovNotify application submission email template.

    Args:
        application: Application object with all relationships loaded
        provider_details_port: Port for fetching provider details

    Returns:
        Dictionary with all template variables required by GovNotify application submission email template
    """
    client = application.client
    deceased = application.deceased

    def format_address(address: Address | None) -> str:
        if not address:
            return "N/A"

        parts = [
            address.address_line_1,
            address.address_line_2,
            address.town_or_city,
            address.county,
            address.postcode,
        ]
        return "\n".join(part for part in parts if part)

    if client.home_address:
        home_address = format_address(client.home_address)
    else:
        home_address = "No fixed abode"

    if client.correspondence_address:
        correspondence_address = format_address(client.correspondence_address)
    elif client.correspondence_address_source == AddressSource.USE_PROVIDER_ADDRESS:
        correspondence_address = "Same as office address"
    else:
        correspondence_address = "Same as home address"

    if not client.correspondence_recipient_name:
        correspondence_recipient = "Client"
    else:
        recipient_type = (
            client.correspondence_recipient_type.value
            if client.correspondence_recipient_type
            else "Unknown"
        )
        recipient_name = client.correspondence_recipient_name or "Unknown"
        correspondence_recipient = f"{recipient_name} ({recipient_type})"

    matter_type = application.proceeding.matter_type

    if application.public_bodies:
        public_body_descriptions = [
            pb.public_body_description for pb in application.public_bodies
        ]
        public_body_description = ", ".join(public_body_descriptions)
    else:
        public_body_description = "N/A"

    firm_name = provider_details_port.get_firm_name(
        application.provider.firm_code, application.provider.office_id
    )
    office_address = format_address(
        provider_details_port.get_office_address(application.provider.office_id)
    )

    coroners_letter_name = (
        application.coroners_letter.file_name
        if application.coroners_letter
        else "Not provided"
    )

    return NotifyApplicationSubmitTemplatePersonalisation(
        laa_reference=str(application.laa_reference),
        application_submitted_at=str(application.created_at),
        client_first_name=client.client_first_name,
        client_last_name=client.client_last_name,
        provider_name=firm_name,
        office_address=office_address,
        office_id=application.provider.office_id,
        client_last_name_at_birth=client.client_last_name_at_birth or "Not provided",
        client_date_of_birth=client.date_of_birth,
        ni_number=client.national_insurance_number or "Not provided",
        previously_applied_for_la=PREVIOUS_APPLICATION_ANSWER_LABELS[
            client.previous_application_answer
        ],
        previous_la_reference=client.prev_application_reference or "Not provided",
        home_address=home_address or "No fixed abode",
        correspondence_address=correspondence_address,
        care_of_recipient=correspondence_recipient,
        relationship=deceased.client_relationship_to_deceased,
        matter_type=matter_type,
        deceased_first_name=deceased.deceased_first_name,
        deceased_last_name=deceased.deceased_last_name,
        date_of_birth=deceased.deceased_date_of_birth,
        date_of_death=deceased.deceased_date_of_death,
        coroners_reference=deceased.coroners_reference,
        other_la_applications="Yes" if deceased.further_information else "No",
        other_la_applications_details=deceased.further_information or "",
        public_authority=public_body_description,
        file_name=coroners_letter_name,
    )
