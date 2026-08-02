# AWS Setup Guide (Lambda + DynamoDB)

Follow these steps to deploy the Habit & Reading Bot to AWS.

## 1. Local Development (Optional)
The bot uses **DynamoDB Local** for local development so you don't need real AWS credentials.
1. Run `docker compose up -d` to start DynamoDB Local.
2. The `AWS_ENDPOINT_URL` in your `.env` file points `boto3` to this local database.
3. Run the table creation script once to initialize the local tables:
   ```bash
   AWS_ENDPOINT_URL=http://localhost:8001 python scripts/create_dynamo_tables.py
   ```
4. Start the bot locally: `uvicorn src.main:app --reload`

## 2. Real DynamoDB Setup (Production)
Run the script against your real AWS account to create the 6 tables:
```bash
# Ensure AWS_ENDPOINT_URL is NOT set, and you have valid AWS credentials loaded
python scripts/create_dynamo_tables.py
```
This script creates tables with `PAY_PER_REQUEST` billing mode, which is highly cost-effective (likely $0/month for this bot) and scales automatically.

## 3. Deployment to AWS Lambda (via SAM)
The bot is deployed as a single AWS Lambda function via AWS SAM (`template.yaml`).
The Lambda function is integrated with API Gateway, which provides the webhook URL for Google Chat.

1. Build the SAM application:
   ```bash
   sam build
   ```
2. Deploy to AWS:
   ```bash
   sam deploy --guided
   ```
   *Follow the prompts and provide the required parameters (Groq API Key, Project Number, etc).*
3. After deployment, SAM will output three URLs:
   * **ApiEndpoint**: The webhook URL to put into the Google Chat API Configuration page.
   * **AdminReminderEndpoint**: URL for the 6 PM reminder.
   * **AdminReminder11pmEndpoint**: URL for the 11 PM reminder.

## 4. Setting up Daily Reminders (Google Cloud Scheduler)
Because Lambda is stateless, it cannot run the APScheduler background tasks. Instead, we use **Google Cloud Scheduler** (which is free) to trigger the bot's reminder endpoints daily.

1. Go to **Google Cloud Console > Cloud Scheduler**.
2. **Create Job 1 (6 PM Nudge):**
   * **Name:** `reading-bot-6pm-nudge`
   * **Frequency:** `0 18 * * *` (Cron format)
   * **Timezone:** `Asia/Kolkata`
   * **Target Type:** HTTP
   * **URL:** `[AdminReminderEndpoint from SAM output]?key=[Your_ADMIN_SECRET]`
   * **HTTP Method:** POST
3. **Create Job 2 (11 PM Accountability):**
   * **Name:** `reading-bot-11pm-accountability`
   * **Frequency:** `0 23 * * *`
   * **Timezone:** `Asia/Kolkata`
   * **Target Type:** HTTP
   * **URL:** `[AdminReminder11pmEndpoint from SAM output]?key=[Your_ADMIN_SECRET]`
   * **HTTP Method:** POST

## 5. Google Chat Service Account (SA) JSON
The bot requires a Service Account JSON file (`sa.json`) to proactively send messages to spaces.
* **Local dev:** Download the JSON key from Google Cloud IAM and save it at `./secrets/sa.json`.
* **Lambda deployment:** The SAM template expects the file at `/tmp/sa.json`. Because `/tmp` is wiped on Lambda cold starts, you will need a separate mechanism (e.g., a Lambda layer, AWS Secrets Manager, or embedding the JSON in an environment variable) to provide this file to the Lambda function in production.
