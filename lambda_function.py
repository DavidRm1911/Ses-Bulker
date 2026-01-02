"""
AWS SES Bulk Email Campaign Lambda Function

This Lambda function sends personalized bulk emails using Amazon SES by:
- Reading recipient data from a CSV file stored in S3
- Personalizing HTML and text email templates with merge fields
- Sending emails in controlled batches to respect SES rate limits
- Handling throttling with automatic retries

Purpose:
- Marketing email campaigns
- Educational program notifications
- Mass communication with personalization

Use Case:
- Marketing teams running email campaigns
- Educational institutions sending program updates
- Organizations needing bulk personalized email delivery

Architecture:
- S3 → CSV with recipient data
- Lambda → Processes recipients and personalizes templates
- SES → Sends emails with throttling control
- CloudWatch → Logs execution results

Author: Cloud Operations Team

Note: All company names, domains, URLs, and identifiable information have been
      replaced with generic placeholders for public distribution.
"""

import boto3
import json
import csv
import io
import time
import re
from urllib.parse import quote
from botocore.exceptions import ClientError


# ========================================
# CONFIGURATION
# ========================================

REGION = 'us-east-1'
SES_CLIENT = boto3.client('ses', region_name=REGION)
S3_CLIENT = boto3.client('s3')

# Regex for S3 URI detection
S3_URI_PATTERN = re.compile(r'^s3://([^/]+)/(.+)$')

# Email discovery column names (in order of preference)
EMAIL_COLUMN_NAMES = ['email', 'Email', 'EMAIL', 'correo', 'Correo', 'e-mail']


# ========================================
# UTILITY FUNCTIONS
# ========================================

def convert_s3_uri_to_https(url: str) -> str:
    """
    Convert S3 URI to HTTPS URL with proper URL encoding.
    
    Transforms s3://bucket/key → https://bucket.s3.amazonaws.com/key
    
    Args:
        url: S3 URI or regular URL
        
    Returns:
        str: HTTPS URL or original URL if not S3 URI
        
    Examples:
        s3://my-bucket/image.jpg → https://my-bucket.s3.amazonaws.com/image.jpg
        https://example.com/test → https://example.com/test (unchanged)
    """
    if not isinstance(url, str) or not url:
        return url
    
    # Already HTTP/HTTPS
    if url.startswith('http://') or url.startswith('https://'):
        return url
    
    # Parse S3 URI
    match = S3_URI_PATTERN.match(url)
    if not match:
        return url
    
    bucket, key = match.group(1), match.group(2)
    encoded_key = quote(key)
    
    return f"https://{bucket}.s3.amazonaws.com/{encoded_key}"


def normalize_asset_urls(config: dict, url_keys: list[str]) -> None:
    """
    Normalize S3 URIs to HTTPS URLs in configuration dictionary (in-place).
    
    This ensures all asset URLs are accessible from email clients that don't
    support S3 URIs directly.
    
    Args:
        config: Configuration dictionary with URL values
        url_keys: List of keys to normalize
    """
    for key in url_keys:
        if key in config and config[key]:
            config[key] = convert_s3_uri_to_https(config[key])


# ========================================
# CSV PROCESSING FUNCTIONS
# ========================================

def read_csv_from_s3(bucket: str, key: str) -> list[dict]:
    """
    Read CSV file from S3 bucket and return as list of dictionaries.
    
    Handles UTF-8 BOM encoding commonly found in Excel-exported CSVs.
    
    Args:
        bucket: S3 bucket name
        key: S3 object key
        
    Returns:
        list[dict]: List of rows as dictionaries
        
    Raises:
        Exception: If S3 object cannot be read
    """
    try:
        response = S3_CLIENT.get_object(Bucket=bucket, Key=key)
        content = response['Body'].read().decode('utf-8-sig')  # Handle BOM
        return list(csv.DictReader(io.StringIO(content)))
    except ClientError as e:
        error_msg = e.response['Error']['Message']
        raise Exception(f"Error reading CSV from S3: {error_msg}")


def find_email_column(fieldnames: list[str]) -> str:
    """
    Detect email column name from CSV headers.
    
    Tries common email column names in order of preference.
    Falls back to first column if no match found.
    
    Args:
        fieldnames: List of CSV column names
        
    Returns:
        str: Name of email column
    """
    for column_name in EMAIL_COLUMN_NAMES:
        if column_name in fieldnames:
            return column_name
    
    # Fallback to first column
    return fieldnames[0] if fieldnames else None


def extract_valid_recipients(csv_data: list[dict]) -> list[dict]:
    """
    Extract and deduplicate valid email recipients from CSV data.
    
    Validation criteria:
    - Email field is not empty
    - Email contains '@' symbol
    - No duplicate emails (case-insensitive)
    
    Args:
        csv_data: List of CSV row dictionaries
        
    Returns:
        list[dict]: List of unique, valid recipient records
    """
    if not csv_data:
        return []
    
    email_column = find_email_column(csv_data[0].keys())
    if not email_column:
        return []
    
    recipients = []
    seen_emails = set()
    
    for row in csv_data:
        email = (row.get(email_column, '') or '').strip().lower()
        
        # Validate email
        if email and '@' in email and email not in seen_emails:
            seen_emails.add(email)
            # Preserve original case for sending
            row['email_original'] = (row.get(email_column, '') or '').strip()
            recipients.append(row)
    
    return recipients


# ========================================
# EMAIL TEMPLATING FUNCTIONS
# ========================================

def personalize_template(template: str, merge_data: dict) -> str:
    """
    Replace merge field placeholders in template with actual values.
    
    Merge fields use {field_name} syntax.
    
    Args:
        template: Email template with {placeholders}
        merge_data: Dictionary of field names to values
        
    Returns:
        str: Personalized content with placeholders replaced
        
    Example:
        template = "Hello {name}, welcome to {program}"
        merge_data = {"name": "John", "program": "AWS Training"}
        result = "Hello John, welcome to AWS Training"
    """
    content = template
    
    # Replace all merge fields
    for key, value in merge_data.items():
        placeholder = f"{{{key}}}"
        replacement = str(value) if value is not None else ''
        content = content.replace(placeholder, replacement)
    
    # Legacy fallback placeholders (for backwards compatibility)
    if '{nombre}' in content and 'nombre' not in merge_data:
        content = content.replace('{nombre}', merge_data.get('name', 'recipient'))
    
    if '{mensaje_personalizado}' in content and 'mensaje_personalizado' not in merge_data:
        content = content.replace('{mensaje_personalizado}', 
                                 merge_data.get('message', 'Thank you for your interest.'))
    
    return content


def build_email_body(recipient_data: dict, config: dict) -> tuple[str, str]:
    """
    Build personalized HTML and text email bodies.
    
    Merges recipient data with configuration to personalize templates.
    Provides fallback content if templates are empty.
    
    Args:
        recipient_data: Recipient-specific data from CSV
        config: Email configuration with templates
        
    Returns:
        tuple: (html_body, text_body)
    """
    # Merge recipient data with config for template personalization
    merge_data = {**config, **recipient_data}
    
    # Personalize templates
    html_body = personalize_template(config['body_html'], merge_data)
    text_body = personalize_template(config['body_text'], merge_data)
    
    # Fallback content for empty templates
    if not (text_body or '').strip():
        text_body = "Email notification"
    
    if not (html_body or '').strip():
        html_body = "<html><body><p>Email notification</p></body></html>"
    
    return html_body, text_body


def get_recipient_email(recipient_data: dict) -> str:
    """
    Extract recipient email address from record.
    
    Tries multiple possible field names for email.
    
    Args:
        recipient_data: Recipient dictionary
        
    Returns:
        str: Email address
    """
    return (recipient_data.get('email_original') or
            recipient_data.get('email') or
            recipient_data.get('Email', ''))


# ========================================
# SES EMAIL SENDING FUNCTIONS
# ========================================

def send_email_via_ses(recipient_data: dict, config: dict) -> dict:
    """
    Send personalized email via Amazon SES.
    
    Args:
        recipient_data: Recipient-specific data from CSV
        config: Email configuration including sender, subject, templates
        
    Returns:
        dict: SES send_email response
        
    Raises:
        ClientError: If SES API call fails
    """
    # Build personalized email content
    html_body, text_body = build_email_body(recipient_data, config)
    recipient_email = get_recipient_email(recipient_data)
    
    # Build SES request parameters
    params = {
        'Source': config['sender'],
        'Destination': {'ToAddresses': [recipient_email]},
        'Message': {
            'Subject': {
                'Charset': 'UTF-8',
                'Data': config['subject']
            },
            'Body': {
                'Html': {
                    'Charset': 'UTF-8',
                    'Data': html_body
                },
                'Text': {
                    'Charset': 'UTF-8',
                    'Data': text_body
                }
            }
        }
    }
    
    # Add configuration set if specified (for tracking)
    if config.get('configuration_set'):
        params['ConfigurationSetName'] = config['configuration_set']
    
    return SES_CLIENT.send_email(**params)


def send_with_retry(recipient_data: dict, config: dict) -> tuple[bool, str]:
    """
    Send email with automatic retry on throttling errors.
    
    SES has rate limits that can cause throttling. This function implements
    a simple retry mechanism with backoff for throttling errors.
    
    Args:
        recipient_data: Recipient-specific data
        config: Email configuration
        
    Returns:
        tuple: (success: bool, error_message: str or None)
    """
    recipient_email = get_recipient_email(recipient_data)
    
    try:
        send_email_via_ses(recipient_data, config)
        return True, None
    except ClientError as e:
        error = e.response.get('Error', {})
        code = error.get('Code', '')
        message = error.get('Message', str(error))
        
        # Detect throttling errors
        is_throttling = 'Throttling' in code or 'rate' in message.lower()
        
        if is_throttling:
            print(f"⚠ Throttling detected for {recipient_email}, retrying in 2s...")
            time.sleep(2)
            
            # Retry once
            try:
                send_email_via_ses(recipient_data, config)
                return True, None
            except Exception as retry_error:
                error_msg = f"{message} | Retry failed: {str(retry_error)}"
                return False, error_msg
        
        return False, message
    except Exception as e:
        return False, str(e)


# ========================================
# BATCH PROCESSING FUNCTIONS
# ========================================

def process_recipients_in_batches(recipients: list[dict], config: dict) -> dict:
    """
    Process recipients in controlled batches with rate limiting.
    
    SES has sending rate limits. This function processes recipients in batches
    with delays between batches to avoid throttling.
    
    Args:
        recipients: List of recipient dictionaries
        config: Email configuration including batch_size and batch_delay
        
    Returns:
        dict: Processing results with counts and errors
    """
    results = {
        'sent': 0,
        'failed': 0,
        'errors': []
    }
    
    batch_size = config.get('batch_size', 14)
    batch_delay = config.get('batch_delay', 0.5)
    total_recipients = len(recipients)
    
    print(f"Processing {total_recipients} recipients in batches of {batch_size}...")
    
    for index, recipient in enumerate(recipients, start=1):
        recipient_email = get_recipient_email(recipient)
        
        # Send email with retry logic
        success, error_message = send_with_retry(recipient, config)
        
        if success:
            results['sent'] += 1
            print(f"✓ [{index}/{total_recipients}] Sent to {recipient_email}")
        else:
            results['failed'] += 1
            results['errors'].append({
                'email': recipient_email,
                'error': error_message
            })
            print(f"✗ [{index}/{total_recipients}] Failed for {recipient_email}: {error_message}")
        
        # Batch delay to respect SES rate limits
        if index % batch_size == 0 and index < total_recipients:
            print(f"⏸ Batch complete ({index}/{total_recipients}), sleeping {batch_delay}s...")
            time.sleep(batch_delay)
    
    return results


# ========================================
# CONFIGURATION BUILDER
# ========================================

def build_email_config(event: dict) -> dict:
    """
    Build email configuration from Lambda event with defaults.
    
    Args:
        event: Lambda event dictionary
        
    Returns:
        dict: Complete email configuration
    """
    config = {
        # S3 source
        'bucket': event.get('bucket_name', 'email-campaigns'),
        'csv_file': event.get('csv_file', 'recipients.csv'),
        
        # SES configuration
        'sender': event.get('sender', 'notifications@example.com'),
        'configuration_set': event.get('configuration_set', 'email-tracking'),
        'subject': event.get('subject', 'Important Update'),
        
        # Rate limiting
        'batch_size': event.get('batch_size', 14),
        'batch_delay': event.get('batch_delay', 0.5),
        'max_emails': event.get('max_emails'),  # Optional limit for testing
        
        # Email content URLs (sanitized placeholders)
        'cta_url': event.get('cta_url', 'https://example.com/signup'),
        'meeting_url': event.get('meeting_url', 'https://example.com/meeting'),
        'community_url': event.get('community_url', 'https://example.com/community'),
        
        # Asset URLs (sanitized placeholders)
        'img_logo_url': event.get('img_logo_url', 'https://cdn.example.com/images/logo.jpg'),
        'img_linkedin_url': event.get('img_linkedin_url', 'https://cdn.example.com/images/linkedin.png'),
        'img_twitter_url': event.get('img_twitter_url', 'https://cdn.example.com/images/twitter.png'),
        'img_instagram_url': event.get('img_instagram_url', 'https://cdn.example.com/images/instagram.png'),
        'img_web_url': event.get('img_web_url', 'https://cdn.example.com/images/web.png'),
        
        # Social media URLs (sanitized placeholders)
        'url_linkedin': event.get('url_linkedin', 'https://linkedin.com/company/example'),
        'url_twitter': event.get('url_twitter', 'https://twitter.com/example'),
        'url_instagram': event.get('url_instagram', 'https://instagram.com/example'),
        'url_web': event.get('url_web', 'https://example.com'),
        
        # Social media display text
        'txt_linkedin': event.get('txt_linkedin', 'Example Org'),
        'txt_twitter': event.get('txt_twitter', 'Example Org'),
        'txt_instagram': event.get('txt_instagram', '@example'),
        'txt_web': event.get('txt_web', 'www.example.com'),
        
        # Email templates
        'body_html': event.get('body_html', get_default_html_template()),
        'body_text': event.get('body_text', get_default_text_template())
    }
    
    # Normalize any S3 URIs to HTTPS URLs
    url_keys = [
        'cta_url', 'meeting_url', 'community_url',
        'img_logo_url', 'img_linkedin_url', 'img_twitter_url',
        'img_instagram_url', 'img_web_url'
    ]
    normalize_asset_urls(config, url_keys)
    
    return config


def get_default_html_template() -> str:
    """
    Return default HTML email template.
    
    This is a responsive HTML email template with professional styling.
    All branding and company-specific content has been replaced with placeholders.
    
    Returns:
        str: HTML email template
    """
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>Email Notification</title>
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@400;600;700&display=swap" rel="stylesheet">
<style>
    body { margin:0; padding:0; background:#f3f4f6; font-family:'Poppins', Arial, sans-serif; }
    table { border-collapse:collapse; font-family:'Poppins', Arial, sans-serif; }
    .container { width:100%; max-width:800px; background:#ffffff; border-radius:12px; overflow:hidden; }
    .header { height:64px; background:#2563eb; }
    .content { padding:20px 26px; color:#111827; font-size:16px; line-height:26px; }
    .logo { text-align:center; margin:10px 0; }
    .btn { display:inline-block; padding:12px 24px; background:#2563eb; color:#ffffff; 
           text-decoration:none; border-radius:8px; font-weight:600; }
    .footer { padding:20px 26px; color:#6b7280; font-size:14px; }
</style>
</head>
<body>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0">
<tr>
<td align="center" style="padding:20px;">
<table role="presentation" class="container" cellpadding="0" cellspacing="0">
<tr><td class="header"></td></tr>
<tr>
<td class="content">
<div class="logo">
<img src="{img_logo_url}" alt="Logo" style="max-width:200px; height:auto;">
</div>
<p>Hello {name},</p>
<p>This is a notification from our system.</p>
<p style="text-align:center; margin:20px 0;">
<a href="{cta_url}" class="btn">Take Action</a>
</p>
<p>If you have any questions, please don't hesitate to contact us.</p>
<p>Best regards,<br><strong>The Team</strong></p>
</td>
</tr>
<tr><td class="footer">
<p>&copy; 2025 Example Organization. All rights reserved.</p>
</td></tr>
</table>
</td>
</tr>
</table>
</body>
</html>"""


def get_default_text_template() -> str:
    """
    Return default plain text email template.
    
    Returns:
        str: Plain text email template
    """
    return """
Hello {name},

This is a notification from our system.

To take action, please visit: {cta_url}

If you have any questions, please don't hesitate to contact us.

Best regards,
The Team
"""


# ========================================
# MAIN LAMBDA HANDLER
# ========================================

def lambda_handler(event, context):
    """
    Main Lambda handler for bulk email campaigns via SES.
    
    Process:
    1. Build email configuration from event
    2. Read recipient list from S3 CSV
    3. Validate and deduplicate recipients
    4. Process recipients in batches with rate limiting
    5. Return execution summary
    
    Args:
        event: Lambda event with email configuration
        context: Lambda context object
        
    Returns:
        dict: Response with status code and execution summary
        
    Example event:
    {
        "bucket_name": "email-campaigns",
        "csv_file": "recipients.csv",
        "sender": "notifications@example.com",
        "subject": "Important Update",
        "batch_size": 14,
        "batch_delay": 0.5
    }
    """
    print("Starting bulk email campaign...")
    
    # Build configuration
    config = build_email_config(event)
    
    try:
        # Read recipients from S3 CSV
        csv_path = f"s3://{config['bucket']}/{config['csv_file']}"
        print(f"Reading recipients from {csv_path}...")
        
        csv_data = read_csv_from_s3(config['bucket'], config['csv_file'])
        recipients = extract_valid_recipients(csv_data)
        
        if not recipients:
            return {
                'statusCode': 400,
                'body': json.dumps({
                    'error': 'No valid email recipients found in CSV'
                })
            }
        
        # Apply max_emails limit if specified (useful for testing)
        if config.get('max_emails'):
            original_count = len(recipients)
            recipients = recipients[:config['max_emails']]
            if original_count > config['max_emails']:
                print(f"Limiting to {config['max_emails']} recipients (of {original_count} total)")
        
        print(f"Found {len(recipients)} unique valid recipients")
        
        # Process recipients in batches
        results = process_recipients_in_batches(recipients, config)
        
        # Calculate success rate
        total = len(recipients)
        success_rate = (results['sent'] / total * 100) if total > 0 else 0
        
        # Build response
        print(f"\n{'='*60}")
        print(f"Campaign completed")
        print(f"Sent: {results['sent']}")
        print(f"Failed: {results['failed']}")
        print(f"Success rate: {success_rate:.1f}%")
        print(f"{'='*60}")
        
        return {
            'statusCode': 200,
            'body': json.dumps({
                'message': 'Email campaign completed',
                'sent': results['sent'],
                'failed': results['failed'],
                'success_rate': f"{success_rate:.1f}%",
                'errors': results['errors'][:10]  # Limit error details in response
            })
        }
    
    except Exception as e:
        error_msg = str(e)
        print(f"❌ Campaign failed: {error_msg}")
        
        return {
            'statusCode': 500,
            'body': json.dumps({
                'error': error_msg
            })
        }
