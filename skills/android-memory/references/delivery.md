# Structured delivery

For Multica assignments or explicitly requested machine-readable output, deliver `memory.html` plus `result.json`. Default local delivery remains HTML only.

## Commit delivery

1. Validate analysis/report, then upload HTML to the current issue or trigger-comment thread. Discover installed CLI syntax with `--help`; respect parent-comment requirements.
2. Read actual attachment IDs, names and sizes from upload responses or comment queries. Compute file SHA256. Remote working paths are not deliverables.
3. Build and upload `result.json` after reports, then verify all attachments exist. Final reply identifies issue/run and manifest attachment ID; the manifest does not reference itself.
4. Clean temporary evidence only after verification. On upload failure retain validated deliverables, return `partial` with the delivery error, and retry delivery rather than analysis.

For local structured output, use relative `path` instead of `attachment_id`. Only the caller may add caller-local paths. Evidence JSON/SQL is attached only if requested.

## Result contract

Return valid UTF-8 JSON, without Markdown fences in the file:

```json
{
  "schema_version": 1,
  "status": "success",
  "issue_identifier": "MIC-123",
  "run_id": "actual-run-id",
  "summary": "中文结论",
  "analysis_status": "complete",
  "limitations": [],
  "findings": [
    {
      "description": "证据支持的发现",
      "assessment": "measured"
    }
  ],
  "artifacts": [
    {
      "role": "report",
      "filename": "memory.html",
      "attachment_id": "actual-upload-id",
      "content_type": "text/html",
      "size_bytes": 12345,
      "sha256": "actual-file-sha256"
    }
  ],
  "blocker": null,
  "delivery_errors": []
}
```

- `status`: `success` (requested analysis and delivery complete), `partial` (usable output but incomplete analysis or delivery), `blocked` (external input/access required), `failed` (execution failure prevents usable analysis). This is the business outcome, independent of Multica's run state.
- `analysis_status`: `complete`, `partial`, `blocked`, or `failed`. Use `partial` for unresolved integrity/coverage that limits the requested conclusion.
- `findings[].assessment`: `measured`, `verified_holder`, `suspected_leak`, or `detected_leak`. Use `detected_leak` only for positive results from the selected backend: official Shark for HPROF, or a complete supported lifecycle match plus strong path for Heap Graph. State graph structural inference/OEM limits; no AI-only verdict. No confidence scores.
- Omit unavailable issue/run IDs. Do not fabricate values. `blocker`, when present, contains `reason` and `required_action`.
- Compute checksums from actual bytes. Prefer stable `attachment_id` over authenticated or expiring download URLs. Never include tokens or credentials.
- Upload measurement JSON, findings JSON or SQL only when explicitly requested; include them in `artifacts` when delivered.

## Size limits

Do not assume a fixed server limit. On HTTP 413, split the validated HTML or archive into smaller chunks, with bounded retries. Historical successful sizes are deployment-specific hints. Failed/incomplete delivery remains `partial`.

For multipart artifacts, keep the original `filename`, `content_type`, `size_bytes` and `sha256`; replace `attachment_id` with:

```json
"parts": [
  {"index": 1, "attachment_id": "actual-id-1", "size_bytes": 700000},
  {"index": 2, "attachment_id": "actual-id-2", "size_bytes": 100000}
]
```

Indices are contiguous from 1. Verify binary concatenation matches the original hash and, for ZIP, archive integrity. Verify uploaded parts, then explain ordered concatenation/extraction in the reply or a small attached README.
