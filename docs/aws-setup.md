# AWS setup checklist

Do these steps once, in order, before a live run. Each step was checked against the AWS docs. Links are at the end.

Replace three placeholders everywhere they appear:

- `ACCOUNT_ID` is your 12 digit AWS account ID.
- `BUCKET` is the S3 bucket for the Amazon Quick export (step 8).
- `dhyeydesai` is the IAM user name in the examples. Use your own if it differs.

## 1. Sign in and find your account ID

1. Sign in to the AWS Management Console as the IAM user.
2. Open the account menu in the top right corner. Your account ID is shown there.
3. Or run this after step 5: `aws sts get-caller-identity --query Account --output text`

## 2. Confirm Amazon Ergo is available to you (no access request)

Amazon Bedrock no longer has a Model access page. Serverless models are available in each Region automatically, and access is controlled with IAM instead. You do not request access to Amazon Ergo.

To check it in the console:

1. Open the Amazon Bedrock console in us-east-1 (N. Virginia).
2. In the navigation pane, under **Test**, choose **Chat / Text playground**.
3. Choose **Select model**, then pick Amazon Ergo-1.0 and send a short message.

If it answers, the model works for your account.

About us-east-2: Ergo has no in-Region option. When you call `us.amazon.ergo-1.0` from us-east-1, Bedrock routes the request to us-east-2 (Ohio). The model card shows this routing. The docs describe no separate enablement step for us-east-2. The one thing you need there is permission in your IAM policy (step 3), because the policy must name the model ARN in every Region the profile uses.

## 3. Create the IAM policy and attach it to your user

Create a customer managed policy with this JSON. It allows only what this repo uses.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "InvokeErgoThroughInferenceProfiles",
      "Effect": "Allow",
      "Action": ["bedrock:InvokeModel"],
      "Resource": [
        "arn:aws:bedrock:us-east-1:ACCOUNT_ID:inference-profile/us.amazon.ergo-1.0",
        "arn:aws:bedrock:us-east-1:ACCOUNT_ID:inference-profile/global.amazon.ergo-1.0"
      ]
    },
    {
      "Sid": "InvokeErgoFoundationModel",
      "Effect": "Allow",
      "Action": ["bedrock:InvokeModel"],
      "Resource": [
        "arn:aws:bedrock:us-east-1::foundation-model/amazon.ergo-1.0",
        "arn:aws:bedrock:us-east-2::foundation-model/amazon.ergo-1.0",
        "arn:aws:bedrock:::foundation-model/amazon.ergo-1.0"
      ]
    },
    {
      "Sid": "OptionalInspectInferenceProfiles",
      "Effect": "Allow",
      "Action": ["bedrock:GetInferenceProfile", "bedrock:ListInferenceProfiles"],
      "Resource": "arn:aws:bedrock:*:ACCOUNT_ID:inference-profile/*"
    },
    {
      "Sid": "ExportToS3",
      "Effect": "Allow",
      "Action": ["s3:PutObject"],
      "Resource": "arn:aws:s3:::BUCKET/dispute-triage/*"
    },
    {
      "Sid": "OptionalListBucket",
      "Effect": "Allow",
      "Action": ["s3:ListBucket"],
      "Resource": "arn:aws:s3:::BUCKET"
    }
  ]
}
```

Notes on this policy:

- The Converse API needs the `bedrock:InvokeModel` action. Streaming is not used here, so `InvokeModelWithResponseStream` is not needed.
- When a policy names a cross-Region inference profile, it must also name the foundation model in each Region the profile can route to. That is why both us-east-1 and us-east-2 are listed.
- The Region-less ARN (`arn:aws:bedrock:::foundation-model/amazon.ergo-1.0`) is only needed for the global profile. Delete it and the global profile line if you only use `us.amazon.ergo-1.0`.
- The S3 statements are only needed for the S3 export used by Path 3 in [quick-setup.md](quick-setup.md) (console Quick). Paths 1 and 2 work with local files. Delete the S3 statements if you skip Path 3.

Create a dedicated IAM user for this work, for example `cb-builder`, instead of using the root user. Give it console access and the two policies below.

1. Open the IAM console and choose **Users**, then **Create user**.
2. Enter the user name, for example `cb-builder`. Tick **Provide user access to the AWS Management Console**, set a password, and finish.
3. Open the user. On the **Permissions** tab, choose **Add permissions**, then **Create inline policy**, then the **JSON** option. Paste the JSON above with your values filled in, choose **Next**, name it (for example `dispute-triage-access`), and choose **Create policy**. An inline policy belongs to this one user.
4. On the same **Permissions** tab, choose **Add permissions**, then **Attach policies directly**. Select the AWS managed policy `SignInLocalDevelopmentAccess`, choose **Next**, then **Add permissions**. `aws login` needs it (step 4).

If you already keep this policy as a customer managed policy, you can attach it in step 4 instead of using an inline policy.

## 4. Allow console sign-in for the CLI (only if you use `aws login`)

`aws login` needs the `SignInLocalDevelopmentAccess` managed policy on the identity. Attach it to your user the same way as in step 3 (**Attach policies directly**). If you sign in as the root user, no extra permission is needed, but an IAM user is the safer choice for daily work.

## 5. Get CLI credentials

Option A: your own computer.

1. Install AWS CLI version 2.32.0 or later. `aws login` is not available in older versions.
2. Sign out of any root session in your browser first. If the browser is still signed in as root, `aws login` can pick up that root session, and the CLI then runs as root. A private browser window avoids this.
3. Run `aws login --profile cb-builder`. Using a named profile keeps this login apart from your other AWS work. Replace `cb-builder` with your user name.
4. When asked for a Region, enter `us-east-1`. A browser opens. Choose **IAM user** and sign in as your dedicated user, not root.
5. Before you confirm, read the identity the CLI shows. The ARN must end in `user/cb-builder`. If it ends in `:root`, answer no, run `aws logout --profile cb-builder`, and start again from step 2.
6. In the same terminal, set the profile for this shell: `export AWS_PROFILE=cb-builder`
7. Check it worked: `aws sts get-caller-identity --profile cb-builder`. The `Arn` must end in `user/cb-builder`.

The CLI refreshes the credentials for up to 12 hours. After that, run `aws login` again. If the machine has no browser, use `aws login --remote`.

Option B: AWS CloudShell.

1. In the console, choose the CloudShell icon in the top navigation bar.
2. The credentials you used to sign in are available in the shell. The AWS CLI is preinstalled.
3. Check `python3 --version` and `git --version` before you continue. This repo needs Python 3.10 or later.

## 6. Install this repo

```bash
git clone https://github.com/DHYEY166/bedrock-dispute-triage.git
cd bedrock-dispute-triage
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q
dispute-triage run --mock
```

The repo is private until you make it public. While it is private, Git needs you to be signed in to GitHub as the owner. If the clone fails with `Authentication failed`, install the GitHub CLI and sign in once:

```bash
gh auth login
```

Choose **GitHub.com**, **HTTPS**, **Yes** to authenticate Git, then **Login with a web browser**, and sign in as the owner. Then clone again. Skip this when the repo is public.

## 7. Cheap smoke test

```bash
dispute-triage run --limit 3
```

This sends 3 cases to Ergo and writes `out/results.csv`, `out/eval_report.md` and the Quick export under `out/export`. Open `out/eval_report.md` and check that the backend says `bedrock` and the tokens and cost are not zero.

How much can it cost? Each call is capped at 8192 output tokens. At the US profile price of 3.30 USD per 1M output tokens, one call cannot exceed about 0.027 USD of output, plus a small input cost. Three cases with one repair retry each is at most 6 calls. So the smoke test has a hard ceiling of roughly 0.17 USD, and it should be far below that. Check your real number in the report.

If you see an error, use the table in the README.

## 8. Full run, with the S3 export for Amazon Quick

Skip this step if you only want local files. It is only needed for Path 3 (console Quick) in [quick-setup.md](quick-setup.md).

1. Create a private bucket in us-east-1. Use the console, or: `aws s3 mb s3://BUCKET --region us-east-1`
2. Make sure the policy from step 3 names this bucket.
3. Run the full set (40 cases):

```bash
dispute-triage run --s3-bucket BUCKET
```

The files land under `s3://BUCKET/dispute-triage/`. The layout is described in the README. Then follow [quick-setup.md](quick-setup.md).

## 9. Clean up

- Delete test files in the bucket you no longer need.
- Run `aws logout` when you finish.

## Sources

- Simplified Bedrock model access: https://aws.amazon.com/blogs/security/simplified-amazon-bedrock-model-access/
- Amazon Ergo-1.0 model card (profiles, routing, prices): https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-ergo-1-0.html
- Prerequisites for inference profiles (policy shape, Regions): https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-prereq.html
- InvokeModel API (Converse uses the same permission): https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_InvokeModel.html
- Login for AWS local development: https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html
- Change permissions for an IAM user: https://docs.aws.amazon.com/IAM/latest/UserGuide/id_users_change-permissions.html
- What is AWS CloudShell: https://docs.aws.amazon.com/cloudshell/latest/userguide/welcome.html
