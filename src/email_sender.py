import base64
import os
import logging
import requests
from typing import List, Optional

# Initialize logging configuration
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def send_email_with_brevo_template(
    to_emails: List[str],
    cc_emails: List[str],
    subject_text: str,
    content: str,
    presigned_url: Optional[str] = None,
    file_name: Optional[str] = "image.png",
) -> bool:
    """Sends a transactional email using a Brevo template id, passing custom template parameters."""

    api_key = os.getenv("BREVO_API_KEY")
    if not api_key:
        logger.error("BREVO_API_KEY is not set")
        return False

    # Map variables to the keys expected by your Brevo template (params.SUBJECT_TEXT and params.CONTENT)
    template_id_str = '1'
    if not template_id_str:
        logging.error("template_id is not set")
        return False
    template_id: int = int(template_id_str)
    logger.info(f'using template id: {template_id}')
    payload = {
        "templateId": template_id,
        "to": [{"email": email} for email in to_emails],
        "params": {"SUBJECT_TEXT": subject_text, "CONTENT": content},
    }

    if cc_emails:
        payload["cc"] = [{"email": email} for email in cc_emails]

    try:
        if presigned_url:
            response = requests.get(presigned_url)
            response.raise_for_status()

            b64_content = base64.b64encode(response.content).decode("utf-8")
            payload["attachment"] = [
                {"content": b64_content, "name": file_name}
            ]

        headers = {
            "accept": "application/json",
            "api-key": api_key,
            "content-type": "application/json",
        }

        logger.info('initiaing email sending . . . ')
        api_url = "https://api.brevo.com/v3/smtp/email"
        api_response = requests.post(api_url, json=payload, headers=headers)

        if api_response.status_code in [201, 202]:
            logger.info("Template email successfully queued via Brevo API.")
            return True
        else:
            logger.error(f"Brevo API error: {api_response.text}")
            return False

    except Exception as e:
        logger.exception(f"Pipeline failure: {str(e)}")
        return False
