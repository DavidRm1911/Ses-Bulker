# SES Bulk Email Campaign Lambda

![AWS Lambda](https://img.shields.io/badge/AWS_Lambda-FF9900?style=flat&logo=awslambda&logoColor=white)
![Python](https://img.shields.io/badge/Python-3670A0?style=flat&logo=python&logoColor=ffdd54)
![SES](https://img.shields.io/badge/Amazon_SES-DD344C?style=flat&logo=amazonaws&logoColor=white)
![S3](https://img.shields.io/badge/S3-569A31?style=flat&logo=amazons3&logoColor=white)

## Overview

This AWS Lambda function sends personalized bulk email campaigns using Amazon SES (Simple Email Service). It reads recipient data from a CSV file stored in S3, personalizes HTML and text email templates with merge fields, and sends emails in controlled batches to respect SES rate limits.

Designed for marketing teams, educational institutions, and organizations that need to send personalized mass communications at scale.

---

## Why This Exists

Sending personalized bulk emails manually is time-consuming and error-prone. This solution enables:

- **Personalized mass communication** – Send thousands of emails with recipient-specific content
- **Rate limit compliance** – Automatic batching and throttling control for SES limits
- **CSV-driven campaigns** – Simple CSV upload to S3 triggers personalized email delivery
- **Automatic retries** – Built-in retry logic for SES throttling errors
- **Cost efficiency** – Serverless execution with pay-per-use pricing

---

## Key Features

✅ CSV-based recipient management from S3  
✅ HTML and plain text template personalization with merge fields  
✅ Controlled batch processing with configurable rate limiting  
✅ Automatic retry on SES throttling errors  
✅ Email deduplication (case-insensitive)  
✅ S3 URI to HTTPS URL conversion for email assets  
✅ SES configuration set support (for tracking and analytics)  
✅ Detailed execution summary with error reporting  
✅ Testing mode with max_emails limit  

---

## Architecture

```
S3 Bucket (CSV with recipients)
        ↓
Lambda Function triggered by API Gateway or EventBridge
        ↓
Read CSV → Extract valid emails → Deduplicate
        ↓
For each recipient:
  - Merge recipient data with template
  - Personalize HTML and text content
  - Send via SES with retry logic
        ↓
Process in batches with delays (rate limiting)
        ↓
Return summary (sent, failed, errors)
        ↓
CloudWatch Logs (execution details)
```

---

## Prerequisites

### 1. Amazon SES Setup

**Verify sender email address or domain:**

```bash
aws ses verify-email-identity \
  --email-address notifications@example.com \
  --region us-east-1
```

**Move out of SES Sandbox** (to send to any recipient):
- Request production access in SES console
- By default, SES is in sandbox mode (can only send to verified addresses)

**Create SES Configuration Set** (optional, for tracking):

```bash
aws ses create-configuration-set \
  --configuration-set Name=email-tracking \
  --region us-east-1
```

### 2. S3 Bucket

Create bucket for CSV recipient files:

```bash
aws s3 mb s3://email-campaigns
```

### 3. Lambda Configuration

- **Runtime:** Python 3.11+
- **Memory:** 256 MB
- **Timeout:** 5 minutes
- **Dependencies:** None (uses boto3 standard library)

### 4. IAM Permissions

**Lambda Execution Role:**

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "ses:SendEmail",
        "ses:SendRawEmail"
      ],
      "Resource": "*"
    },
    {
      "Effect": "Allow",
      "Action": [
        "s3:GetObject"
      ],
      "Resource": "arn:aws:s3:::email-campaigns/*"
    },
    {
      "Effect": "Allow",
      "Action": [
        "logs:CreateLogGroup",
        "logs:CreateLogStream",
        "logs:PutLogEvents"
      ],
      "Resource": "arn:aws:logs:*:*:*"
    }
  ]
}
```

---

## Deployment

### Step 1: Package Lambda Function

```bash
zip lambda_deployment.zip lambda_function.py
```

### Step 2: Deploy to AWS

```bash
aws lambda create-function \
  --function-name ses-bulk-emailer \
  --runtime python3.11 \
  --role arn:aws:iam::YOUR-ACCOUNT:role/LambdaExecutionRole \
  --handler lambda_function.lambda_handler \
  --zip-file fileb://lambda_deployment.zip \
  --timeout 300 \
  --memory-size 256
```

### Step 3: Prepare CSV File

Create a CSV file with recipient data:

```csv
email,name,company,custom_field
john@example.com,John Doe,Acme Corp,Premium
jane@example.com,Jane Smith,Tech Inc,Standard
```

**Required columns:**
- At least one email column (supports: `email`, `Email`, `EMAIL`, `correo`, etc.)

**Optional columns:**
- Any custom fields for template personalization

Upload to S3:

```bash
aws s3 cp recipients.csv s3://email-campaigns/
```

---

## Configuration

### Lambda Event Structure

```json
{
  "bucket_name": "email-campaigns",
  "csv_file": "recipients.csv",
  "sender": "notifications@example.com",
  "configuration_set": "email-tracking",
  "subject": "Important Update from Our Team",
  "batch_size": 14,
  "batch_delay": 0.5,
  "max_emails": 100,
  "cta_url": "https://example.com/signup",
  "meeting_url": "https://example.com/meeting",
  "body_html": "<html>...</html>",
  "body_text": "Plain text version..."
}
```

### Configuration Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `bucket_name` | string | `email-campaigns` | S3 bucket with CSV |
| `csv_file` | string | `recipients.csv` | CSV filename in S3 |
| `sender` | string | `notifications@example.com` | Verified SES sender |
| `configuration_set` | string | `email-tracking` | SES config set (optional) |
| `subject` | string | `Important Update` | Email subject line |
| `batch_size` | integer | `14` | Emails per batch before delay |
| `batch_delay` | float | `0.5` | Seconds to wait between batches |
| `max_emails` | integer | `null` | Limit for testing (optional) |
| `cta_url` | string | - | Call-to-action URL |
| `meeting_url` | string | - | Meeting/event URL |
| `body_html` | string | default | HTML email template |
| `body_text` | string | default | Plain text template |

---

## CSV Format

### Example CSV

```csv
email,name,company,plan,custom_message
john@example.com,John Doe,Acme Corp,Premium,Thank you for upgrading
jane@example.com,Jane Smith,Tech Inc,Standard,Welcome to our service
```

### Email Column Detection

The function automatically detects the email column by trying:
1. `email`
2. `Email`
3. `EMAIL`
4. `correo` (Spanish)
5. `Correo`
6. `e-mail`

If none found, it uses the first column.

---

## Template Personalization

### Merge Fields

Use `{field_name}` syntax in templates to insert recipient data:

```html
<p>Hello {name},</p>
<p>Your company: {company}</p>
<p>Your plan: {plan}</p>
<p><a href="{cta_url}">Get Started</a></p>
```

### HTML Template Example

```html
<!doctype html>
<html>
<head>
<style>
  body { font-family: Arial, sans-serif; }
  .btn { background: #2563eb; color: white; padding: 12px 24px; }
</style>
</head>
<body>
<p>Hello {name},</p>
<p>{custom_message}</p>
<a href="{cta_url}" class="btn">Take Action</a>
</body>
</html>
```

### Plain Text Template Example

```
Hello {name},

{custom_message}

To get started, visit: {cta_url}

Best regards,
The Team
```

---

## Example Use Cases

- **Marketing Campaigns** – Product launches, promotions, newsletters
- **Educational Programs** – Course enrollment confirmations, class reminders
- **Event Notifications** – Webinar invitations, meeting reminders
- **Transactional Emails** – Welcome emails, password resets (at scale)
- **Survey Distribution** – Customer feedback requests with personalized links

---

## Rate Limiting and Throttling

### SES Rate Limits

Amazon SES has sending rate limits based on your account:
- **Sandbox:** 1 email/second, 200 emails/24 hours
- **Production:** Varies by account (default: 14 emails/second)

### Batch Processing

The function implements batching to respect rate limits:

```python
batch_size = 14  # Send 14 emails
batch_delay = 0.5  # Wait 0.5 seconds before next batch
```

This results in ~28 emails/second, suitable for most SES production limits.

### Automatic Retry

If SES returns a throttling error, the function:
1. Detects throttling via error code or message
2. Waits 2 seconds
3. Retries once
4. Logs failure if retry also fails

---

## Execution Summary

### Success Response

```json
{
  "statusCode": 200,
  "body": {
    "message": "Email campaign completed",
    "sent": 487,
    "failed": 13,
    "success_rate": "97.4%",
    "errors": [
      {
        "email": "invalid@example.com",
        "error": "Address blacklisted"
      }
    ]
  }
}
```

### Error Response

```json
{
  "statusCode": 500,
  "body": {
    "error": "Error reading CSV from S3: Access Denied"
  }
}
```

---

## Monitoring and Debugging

### CloudWatch Logs

Monitor execution in CloudWatch Logs:

```bash
aws logs tail /aws/lambda/ses-bulk-emailer --follow
```

### Key Log Messages

```
✓ [1/500] Sent to john@example.com
✗ [2/500] Failed for jane@example.com: Address blacklisted
⚠ Throttling detected for test@example.com, retrying in 2s...
⏸ Batch complete (50/500), sleeping 0.5s...
```

### SES Metrics

Track email delivery in SES console:
- Bounces
- Complaints
- Delivery rate
- Open rate (if using configuration set with SNS tracking)

---

## Testing

### Test with Limited Recipients

```json
{
  "bucket_name": "email-campaigns",
  "csv_file": "test-recipients.csv",
  "sender": "notifications@example.com",
  "subject": "Test Email",
  "max_emails": 10
}
```

This processes only the first 10 recipients.

### Dry Run (Manual Testing)

Before production, test with:
1. Small CSV (5-10 recipients)
2. Verified test email addresses
3. `max_emails` limit enabled

---

## Important Notes

> **Sender Verification:** SES requires sender email/domain to be verified before sending.

> **Sandbox Limitations:** In SES sandbox, you can only send to verified recipients. Request production access for real campaigns.

> **Rate Limits:** Adjust `batch_size` and `batch_delay` based on your SES sending limits.

> **Bounce Handling:** Implement SNS notifications for bounces and complaints to maintain sender reputation.

---

## Security Considerations

- ✅ Uses IAM roles (no hardcoded credentials)
- ✅ Least-privilege IAM permissions
- ✅ S3 access restricted to specific bucket/prefix
- ✅ SES configuration set for tracking (optional but recommended)
- ✅ Email validation and deduplication
- ✅ CloudTrail logging for audit trail

---

## Advanced Features

### S3 URI Conversion

The function automatically converts S3 URIs to HTTPS URLs:

```python
s3://my-bucket/logo.jpg → https://my-bucket.s3.amazonaws.com/logo.jpg
```

This ensures email clients can access images and assets.

### UTF-8 BOM Handling

Handles Excel-exported CSVs with UTF-8 BOM encoding correctly.

### Multiple Email Column Names

Automatically detects email columns with various names (internationalization support).

---

## Troubleshooting

### No emails sent

**Check:**
- SES sender is verified (`aws ses list-verified-email-addresses`)
- SES is in production mode (not sandbox)
- Lambda has SES permissions
- CSV has valid email addresses

### Throttling errors

**Solutions:**
- Increase `batch_delay`
- Decrease `batch_size`
- Request higher SES sending limits

### CSV not found

**Check:**
- S3 bucket name is correct
- CSV file key is correct
- Lambda has S3 GetObject permission

### Invalid template

**Check:**
- HTML template is valid (use online validator)
- Merge fields match CSV column names
- No syntax errors in template

---

## License

This Lambda function is provided as-is for operational use in AWS environments.

---

## Contributing

Potential enhancements:
- Attachment support
- Custom headers
- Reply-to addresses
- Multi-language templates
- A/B testing support
- Unsubscribe link injection

---

## References

- [Amazon SES Developer Guide](https://docs.aws.amazon.com/ses/latest/dg/)
- [SES Sending Limits](https://docs.aws.amazon.com/ses/latest/dg/quotas.html)
- [Lambda Best Practices](https://docs.aws.amazon.com/lambda/latest/dg/best-practices.html)
