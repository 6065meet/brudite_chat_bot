# Habit & Reading Bot for Google Chat

A Python (FastAPI) Google Chat app built for **AWS Lambda** + **DynamoDB**.

1. **Builds reading habits** — onboarding dialog collects timezone and sleep time. Users @mention the bot in DMs to log daily reading progress; streaks are tracked automatically.
2. **Logs reading summaries** — parses book/chapter/summary posts via an LLM, scores quality, auto-detects wague/gibberish/unrelated content and asks the user to rewrite, asks short reflective questions.
3. **Sends DM nudges** — if a user hasn't logged before their stated sleep time, the bot DMs them.
4. **Weekly digest** — every Sunday evening the bot posts a per-member recap of habits, streaks, and reading quality.

---

## 🛠 Local Development Quick Start

The app uses **DynamoDB Local** in Docker to emulate AWS locally.

```bash
# 1. Copy env template and fill in real values
cp .env.example .env

# 2. Start DynamoDB Local
docker compose up -d dynamodb-local

# 3. Create the database tables locally
AWS_ACCESS_KEY_ID=local AWS_SECRET_ACCESS_KEY=local AWS_ENDPOINT_URL=http://localhost:8001 AWS_REGION=ap-south-1 python scripts/create_dynamo_tables.py

# 4. Start the bot server
source env/bin/activate
uvicorn src.main:app --reload

# 5. Expose a public HTTPS URL (for Google Chat to reach you)
ngrok http 8000
```
Set the `ngrok` URL as your HTTP endpoint in the Google Chat API Console.

---

## 🚀 AWS Lambda Deployment

The application is 100% serverless. Since you are not using the AWS CLI or AWS SAM, follow these steps to deploy using the AWS Management Console:

### 1. Provision Production DynamoDB Tables
Create the NoSQL table to store bot data. Since you aren't using the AWS CLI, you will do this manually in the console:
1. Log in to the **AWS Console** and go to **DynamoDB**.
2. Click **Create table**.
3. Create exactly **1 table** (this uses the AWS Single-Table Design pattern). Under "Table settings", choose "Customize settings" and select **On-Demand** billing (PAY_PER_REQUEST) to stay in the free tier:

   * **Table name:** `rbot-data`
   * **Partition key:** `pk` (String)
   * **Sort key:** `sk` (String)

4. Scroll down to **Secondary indexes** and click **Create global index** TWICE to add the following two indexes:
   * **Index 1:**
     * Partition key: `gsi1pk` (String)
     * Sort key: `gsi1sk` (String)
     * Index name: `gsi1`
   * **Index 2:**
     * Partition key: `gsi2pk` (String)
     * Sort key: `gsi2sk` (String)
     * Index name: `gsi2`

5. Click **Create table** at the very bottom!

### 2. IAM Role for Lambda
Create a permission policy so your Lambda can read and write to the DynamoDB tables.
1. Go to **IAM** > **Roles** > **Create role**.
2. Select **AWS Service** and **Lambda**.
3. Add the `AWSLambdaBasicExecutionRole` policy (for CloudWatch logging).
4. Create an inline policy allowing DynamoDB access to your tables:
   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Effect": "Allow",
         "Action": ["dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:GetItem", "dynamodb:Query", "dynamodb:Scan"],
          "Resource": [
            "arn:aws:dynamodb:*:*:table/rbot-data",
            "arn:aws:dynamodb:*:*:table/rbot-data/index/*"
          ]
       }
     ]
   }
   ```
5. **Role name:** `HabitReadingBotRole`.

### 3. Build & Zip the Lambda Code
Lambda needs your dependencies bundled into the deployment package since it runs on Linux (`x86_64`). If you're on a Mac or Windows, plain `pip install` grabs the wrong-platform wheels, so target the platform explicitly:

```bash
# In the chat_bot directory
rm -rf package function.zip
pip install -r requirements-lambda.txt \
  -t package \
  --platform manylinux2014_x86_64 \
  --python-version 3.12 \
  --only-binary=:all: \
  --upgrade
cp -r src package/
cd package && zip -r ../function.zip . -x "*.pyc" && cd ..
```
*This produces a `function.zip` file.*

### 4. Deploy to AWS Lambda
1. Go to **AWS Lambda** > **Create function**.
2. **Function name:** `HabitReadingBot`
3. **Runtime:** `Python 3.12`
4. **Change default execution role:** Select **Use an existing role** and choose `HabitReadingBotRole`.
5. Click **Create function**.
6. Under **Code**, click **Upload from** > **.zip file** and upload the `function.zip` you just created.
7. Under **Runtime settings**, edit the **Handler** to be: `src.main.handler`
8. **Set Environment Variables:** Go to **Configuration** > **Environment variables** and add `GROQ_API_KEY`, `GOOGLE_PROJECT_NUMBER`, `GOOGLE_APPLICATION_CREDENTIALS` (you can paste the raw JSON string into this variable), and `ADMIN_SECRET`.

### 5. API Gateway Setup
1. Go to **API Gateway** > **Create API** > **HTTP API**.
2. **API name:** `HabitReadingBotAPI`
3. **Add integration:** Select **Lambda** and choose `HabitReadingBot`.
4. **Configure routes:**
   * Method: `ANY`
   * Resource path: `/{proxy+}`
5. Copy the **Invoke URL** (e.g., `https://xxxx.execute-api.region.amazonaws.com`). 
6. Append `/chat/events` to it and paste it into the **Google Chat API Configuration page**.

---

## ⚙️ Environment Variables

When deploying to AWS Lambda or testing locally in `.env`, you must provide:

| Variable | Description |
|---|---|
| `GROQ_API_KEY` | Your API key from Groq for LLM features (llama-3.1-8b-instant). |
| `GOOGLE_PROJECT_NUMBER` | The Google Cloud project number where the Chat API is enabled. |
| `GOOGLE_APPLICATION_CREDENTIALS` | Path to the Service Account JSON (e.g. `/secrets/sa.json`). |
| `ADMIN_SECRET` | A secure random string used to protect the Cloud Scheduler endpoints. |
| `AWS_REGION` | (Local only) E.g., `ap-south-1` |
| `AWS_ENDPOINT_URL` | (Local only) Set to `http://localhost:8001` to use DynamoDB Local. Leave blank in AWS. |

> **Note on Service Account:** The Google Chat bot requires a Service Account JSON file (`sa.json`) to proactively send reminders. Locally, place this in `./secrets/sa.json`. On AWS Lambda, you must pass this via AWS Secrets Manager or embed the JSON directly in the Lambda environment variables depending on your infrastructure preference.

---

## ⏱ Google Cloud Scheduler Setup

Because AWS Lambda freezes between requests, it cannot run the APScheduler background tasks. Instead, we use **Google Cloud Scheduler** (which is free) to ping the Lambda function at specific times to send the group nudges and personal reminders.

From your API Gateway setup above, you have an Invoke URL (e.g., `https://xxxx.execute-api.region.amazonaws.com`).

1. Go to **Google Cloud Console > Cloud Scheduler**.
2. **Create Job 1 (6 PM Nudge):**
   * **Name:** `reading-bot-6pm-nudge`
   * **Frequency:** `0 18 * * *` (Cron format)
   * **Timezone:** `Asia/Kolkata`
   * **Target Type:** HTTP
   * **URL:** `[Your API Gateway Invoke URL]/admin/reading-reminder-6pm?key=[Your_ADMIN_SECRET]`
   * **HTTP Method:** POST
3. **Create Job 2 (11 PM Accountability):**
   * **Name:** `reading-bot-11pm-accountability`
   * **Frequency:** `0 23 * * *`
   * **Timezone:** `Asia/Kolkata`
   * **Target Type:** HTTP
   * **URL:** `[Your API Gateway Invoke URL]/admin/reading-reminder-11pm?key=[Your_ADMIN_SECRET]`
   * **HTTP Method:** POST

---

## Tech Stack
| Concern | Choice |
|---|---|
| Platform | Google Chat (HTTP endpoint app) |
| Language | Python 3.12, FastAPI + Mangum |
| LLM | Groq API (`GROQ_API_KEY` + `GROQ_MODEL=llama-3.1-8b-instant`) |
| DB | AWS DynamoDB (Boto3 + Dataclasses) |
| Cloud Infra | AWS Lambda + API Gateway |
| Async Jobs | Google Cloud Scheduler |
