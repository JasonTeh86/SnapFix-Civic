# SnapFix Civic

SnapFix Civic helps residents report local civic problems quickly and accurately. Snap a photo, describe the issue, and an AI assistant classifies it, assesses urgency, routes it to the right city department, and generates a clean report ready for a city's 311 system.

This is a demonstration prototype using fictional data only. It is not connected to a real council database. AI output is advisory; a human council officer makes the final decision.

It is a rebuild of a PartyRock app as a small AWS web app: a static site on S3 and CloudFront, and a REST API (API Gateway) with one Python 3.13 Lambda per AI widget. The Lambdas call Amazon Bedrock with the Converse API.

## Widgets

| Section | Widget | Type |
|---|---|---|
| Intro | SnapFix Civic | Static text |
| Citizen Issue Reporting | Upload Photo of Issue | File upload (image, optional, max 3 MB) |
| | Describe the Issue | Text input |
| | Issue Location Type | Dropdown |
| | Issue Location Address | Text input |
| AI Intelligence Centre | Issue Category | AI text |
| | Urgency Score | AI text |
| | Department Routing | AI text |
| | Duplicate Detection | AI text |
| Report Management | Simulate Status Stage | Dropdown (optional) |
| | Citizen Report Summary | AI text |
| | Status Tracking | AI text (simulated) |
| Resolution & Repair Updates | Council resolution dashboard | Read-only. Shows council-provided updates for the report's status. The prototype uses labelled sample data, not a real council system. |

"Run All" starts every AI widget at once. A widget that uses another widget's result (for example Urgency Score uses Issue Category) waits for that result.

## Files

| Path | Purpose |
|---|---|
| `.kiro/steering/project.md` | Rules for every chat (AWS profile and region, safety rules) |
| `infra/template.yaml` | AWS SAM template: S3, CloudFront, API Gateway, Lambdas, log groups, IAM |
| `frontend/index.html` | The whole web page (inline CSS and JS) |
| `frontend/config.js` | `window.APP_CONFIG = { apiUrl, apiKey }`. Placeholder, generated at deploy time, git-ignored |
| `backend/issue_category/app.py` | Lambda for Issue Category |
| `backend/urgency_score/app.py` | Lambda for Urgency Score |
| `backend/department_routing/app.py` | Lambda for Department Routing |
| `backend/duplicate_detection/app.py` | Lambda for Duplicate Detection |
| `backend/citizen_report_summary/app.py` | Lambda for Citizen Report Summary |
| `backend/status_tracking/app.py` | Lambda for Status Tracking |
| `backend/repair_verification/app.py` | Lambda for the former Repair Verification widget. Still deployed, but the page no longer calls it. |
| `*.png`, `widget.txt` | Original PartyRock screenshots and widget text |

Each Lambda is one file that uses only the Python standard library and boto3, so no `requirements.txt` and no local Python or Docker are needed to deploy.

## Notes

- Each Lambda keeps the widget's original PartyRock prompt and adds layout rules. The model fills a fixed `present_result` structure (Converse forced tool use). The API returns `{"text": ..., "card": {...}}`. The page draws `card` as a dashboard card and uses `text` for Copy and as input to other widgets. If no card comes back, the page shows `text` as before. List fields (key points, details) are plain text, one item per line or `### Title` sections, because the model sometimes garbles JSON arrays.
- Photo: a photo is required. The page blocks Run AI Assessment until a valid image (JPG, PNG, WebP or GIF, max 3 MB) is uploaded. The Issue Category and Urgency Score Lambdas reject requests without one (HTTP 400). Both compare the photo with the written description and return `photo_match` (Consistent, Partly consistent or Inconsistent), which the card shows as a coloured chip. If the two conflict, they base their result on what the photo shows.
- Urgency: only the Urgency Score module assigns the 1-5 score, using a shared rubric (Very Low, Low, Moderate, High, Critical) and evidence rules. The Lambdas then derive the risk badge, priority and timeframe from one table: 1 Low / routine maintenance, 2 Normal / next scheduled maintenance, 3 Medium / inspect within 1-2 weeks, 4 High / within 24-72 hours, 5 Critical / immediate emergency response. Department Routing, Citizen Report Summary, Duplicate Detection and Status Tracking read that score and cannot raise it.
- Status Tracking uses four citizen-facing statuses: Submitted, Under Review, In Progress, Resolved. The older stages map onto them: Assigned → Under Review, Awaiting Verification → In Progress, Completed → Resolved. Department assignment and verification appear as activity updates. Tracking is simulated and not connected to a real council database.

- The API key limits use and spend (2 requests/second, burst 5, 1000 requests/day). It is not authentication, and anyone who can load the site can read it.
- Only the three Bedrock ARNs for the chosen model are allowed, and only `bedrock:InvokeModel`.
- Not deployed yet. Validate with `sam validate --lint --template infra/template.yaml` first.
