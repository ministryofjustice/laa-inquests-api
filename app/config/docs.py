description = """
A valid access token is required to perform the below requests.

## Applications


### Caseworkers
Authorised caseworkers can:

* Read all applications by sending a get request to **/applications/**.
* Read a given application by sending a get request to **/applications/{laa_reference}**. When present, **coronersLetter** includes **coronersLetterId** and **fileName**.
* Read a coroner's letter by sending a get request to **/applications/coroners-letter/{coroners_letter_id}**. The legacy **/applications/{laa_reference}/coroners-letter** path remains available for backwards compatibility.
* Read the claims associated with an application by sending a get request to **/applications/{laa_reference}/claims**. Filter by assessment status with the **assessed** query parameter (true returns claims that are not submitted, false returns submitted claims).
* Read a single claim for an application by sending a get request to **/applications/{laa_reference}/claims/{claim_id}**. The claim evidence and cost template file include their size in bytes where it is known, and the claim decision includes the assessed profit cost and disbursement amounts where they exist.
* Update the merits decision for an application to refused by sending a patch request to **/applications/{laa_reference}/refuse-decision**.
* Update the merits decision for an application to granted by sending a patch request to **/applications/{laa_reference}/grant-decision**.

### Providers
Authorised providers can:
* Create an application by posting to **/applications/**.
* Create a claim by posting to **/applications/{laa_reference}/claim**.
* Upload a coroner's letter by posting to **/applications/upload-coroners-letter**.
* Search for an application by LAA reference by sending a get request to **/applications/search**.


## Claims

### Caseworkers
Authorised caseworkers can:
* Retrieve a piece of claim evidence from SDS by sending a get request to **/claims/evidence/{claim_evidence_id}**. The legacy **/claims/{claim_evidence_id}** path remains available for backwards compatibility.

### Providers
Authorised providers can:
* Upload claim evidence to SDS by posting to **/claims/evidence**. The size of the uploaded file is stored with the evidence. Spreadsheets must be macro-free **.xlsx** workbooks; other Excel formats, macro-enabled workbooks and files whose content does not match their extension are rejected with a 422 whose `detail` is `{code, message}` (`UNSUPPORTED_FILE_TYPE`, `CONTENT_MISMATCH`, `INVALID_SPREADSHEET` or `MACROS_NOT_ALLOWED`). A file that fails the virus check is rejected with a 422 whose `detail` is a string, as is a file with an invalid name (`detail` is `"Invalid file name"`).
* Retrieve a piece of claim evidence from SDS by sending a get request to **/claims/evidence/{claim_evidence_id}**.


## Reports

Reports are returned as CSV file downloads.

### Workflow reporting
Authorised workflow reporting users can:
* Download a report of open applications pending assessment or decision by sending a get request to **/reports/applications/backlog**.
* Download a report of open claims pending assessment or decision by sending a get request to **/reports/claims/backlog**.
* Download a report of all application and claim decisions (including auto approved and auto rejected claims) by sending a get request to **/reports/decisions**. The **from** and **to** query parameters (YYYY-MM-DD, inclusive, UTC) are required and the range must not be longer than one calendar month. Rows are ordered by decision time, oldest first. **Who** is the caseworker's email address, falling back to their name when no email was recorded, and **System** for automatic decisions. If the report cannot be generated in full, an error is returned instead of a file.

### Finance and assurance
Authorised finance and assurance users can:
* Download the payment extract by sending a get request to **/reports/payment-extract**. The **from** and **to** query parameters (YYYY-MM-DD, inclusive) are required and filter on when each payment line was created. If any report data cannot be retrieved, an error is returned instead of a file.


## Notifications

Used by GovNotify for changes in status of notification delivery.
"""

docs_config = {
    "title": "LAA Inquests API",
    "description": description,
    "summary": "API for managing Inquests related legal aid applications. Used by Inquests External UI and Inquests Internal UI.",
    "version": "0.0.1",
    "contact": {
        "name": "Civil Legal Advice",
    },
    "license_info": {
        "name": "MIT Licence",
        "url": "https://github.com/ministryofjustice/laa-inquests-api/blob/main/LICENSE",
    },
    "docs_url": "/",
}
