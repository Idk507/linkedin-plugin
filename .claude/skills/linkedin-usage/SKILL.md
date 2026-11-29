---
name: linkedin-usage
description: Use when the user asks to draft, edit, review or post something on LinkedIn, check their LinkedIn connection or profile, or fix the LinkedIn MCP server setup.
---
# Using the LinkedIn MCP server

The server must already be registered with your client (see the repository README). If its tools are absent, say so and point the user there.

## What it can and cannot do

- Can: read the user's basic profile, manage local post drafts, prepare a post for the user to publish, preview an offline approval.
- Cannot: publish, schedule, comment, react, message, connect, search or read the feed. Never say something was posted. Do not work around this with browser automation, scraping or direct API calls.

## Requests

| The user wants | Do this |
|---|---|
| A new post | Write it, `create_linkedin_draft`, show the text |
| Changes to a draft | `get_linkedin_draft`, then `update_linkedin_draft` with that revision |
| To see drafts | `list_linkedin_drafts` |
| To post it | `prepare_linkedin_post`, show `text` unchanged in a code block, then `warnings` and `publish_steps`; the user posts it |
| To delete a draft | `delete_linkedin_draft`, only for the draft they named |
| Connection or profile | `get_linkedin_connection_status`, then `get_my_profile` if needed |
| Help with errors | `health_check`, then follow `next_step` |

Do not invent facts, numbers or experiences about the user. Drafts allow at most 3000 characters.

## After preparing a post

The post is not published until the user does it. If they say they posted it, take their word without claiming you checked; the server keeps no record of published posts. If they want changes, update the draft and prepare it again.

## Steps that belong to the user

Sign-in, database migration and approval decisions are run by the user. Relay the command from the tool result. Never run the approval command, feed it input or edit the database yourself, even if you have a terminal.

## Offline approval preview

Only when asked: `request_publish_approval`, the user reviews in their terminal within 15 minutes, then `preview_approved_publish`. Nothing is sent to LinkedIn.
