# DTP Expert AI (Backend)

This project is a serverless backend that acts as an automated **Desktop Publishing (DTP) Expert**. It uses Google's **Gemini 2.5 Flash** model to analyze uploaded raster images (logos, labels) and recreate them as clean, production-ready graphics.

## 🔒 Security & Access Control
**This system is Invite-Only.**
It employs a **Strict Whitelist Policy**. Simply logging in via Google is not enough; the user's email must be explicitly manually approved and added to the internal database by the administrator.
* **Unrecognized users:** Blocked immediately (401 Unauthorized).
* **Banned users:** Blocked even if they have a valid token (403 Forbidden).

## 🚀 How It Works
1.  **Input:** Receives an image and a user prompt via a secure API endpoint.
2.  **Authentication:** Verifies the Firebase ID Token.
3.  **Authorization:** Checks the **Firestore Whitelist**. If the user isn't pre-approved by me, the request is rejected instantly.
4.  **AI Processing:** Sends the image to **Vertex AI**, where a system-prompted Gemini model reconstructs the design.
5.  **Rate Limiting:** Checks Firestore to ensure user quotas (token usage/image count) are not exceeded.

## 🛠 Tech Stack
* **Runtime:** Python 3.12 (Google Cloud Functions / Cloud Run)
* **AI Model:** Vertex AI (Gemini 2.5 Flash)
* **Database:** Google Cloud Firestore (Whitelisting & Usage tracking)
* **Auth:** Firebase Admin SDK

## 🔐 Setup
To run this, you need a Google Cloud Project with Vertex AI enabled.
1.  Set `YOUR_PROJECT_ID` in `main.py`.
2.  Ensure your Service Account has `Vertex AI User` and `Firestore User` roles.
3.  Deploy using `gcloud functions deploy`.
