# Dark Pattern Auditor

Dark Pattern Auditor screens interface copy and screenshot journeys for potential deceptive design under India's CCPA Guidelines, 2023. It helps design reviewers, consumer advocates, and researchers document what a user saw, connect it to a legal definition, and identify what still needs verification.

- Audit pasted interface text or one to five ordered screenshots from Streamlit or the command line.
- Get structured findings with canonical clauses, attributed evidence, missing facts, and remediation suggestions.
- Download a JSON report or use the Python audit functions from an evaluation workflow.

## How it works

```mermaid
flowchart TD
    A["Streamlit, CLI or Python API"] --> T["Text input"]
    A --> I["Ordered screenshots"]
    T --> TD["Detect candidate text evidence"]
    I --> IV["Validate original image bytes"]
    IV --> ID["Detect candidates and supporting screen facts"]
    TD --> TV["Check exact text spans"]
    ID --> IC["Validate screen references and order the journey"]
    TV --> C["Classify accepted candidates with Gemini"]
    IC --> C
    L["All 13 canonical definitions from patterns.yaml"] --> C
    C --> V["Validate category IDs and canonical citations"]
    V --> R["Apply evidence status, merge duplicates and report"]
```

Text detection proposes candidate excerpts. The validator accepts exact substrings of the submitted text. Screenshot detection returns two structured lists in one multimodal request: candidate elements and supporting screen facts, such as a displayed total, a fee label, or a visibly checked control. The application checks screenshot references and gives each candidate the ordered journey context. Supporting facts alone add zero classification calls. When a classifier cites a supporting observation ID, the report resolves it to the captured observation and its screenshot number.

LangChain requests structured output, and Pydantic validates its shape. The app supplies the 13 local canonical definitions, including their official examples and metadata. The classification validator checks category IDs and supplies the canonical pattern name and clause. Image findings require independent verification because their evidence is model-extracted. Deduplication validates the proposed groups and retains the original findings if grouping fails. Production loads its definitions directly from YAML and operates without embeddings or a Chroma index.

Each provider attempt has a 30-second timeout. The reliability wrapper allows up to three attempts for retryable failures, including transient provider errors and short-window rate limits, subject to a 90-second retry budget. It uses backoff with jitter and honors retry hints within that budget. Confirmed long-window quota exhaustion stops retries. The UI shows actionable errors and adds no retry loop.

## Evaluation and engineering decisions

### Historical held-out comparison

These are saved final scores from the shared-detection run `heldout-final-v1`. The F1 values cover audits that completed for each approach. The candidate set contained 70 text cases and 14 screenshot cases.

| Approach | Completed audits | Category micro F1 | Finding F1 |
| --- | ---: | ---: | ---: |
| LLM only, with a category list | 56 / 84 | 76.9% | 59.0% |
| All 13 definitions | 57 / 84 | 95.7% | 74.3% |
| Top-3 RAG | 57 / 84 | 88.9% | 70.3% |

All 14 screenshot cases failed in shared detection, so the comparison describes completed text audits. The denominators also vary slightly across approaches. Full context achieved the best saved scores and removed an embedding call and index dependency from production. That choice used the held-out results. A fresh evaluation set would be needed to estimate the chosen architecture's performance independently. The historical comparison, dataset, and metrics code are documented in [evaluation/README.md](evaluation/README.md).

### Multimodal debugging case study

Two baseline runs on the same three-screen synthetic checkout extracted all three target observations, but classification accepted only **3/6 expected candidate instances** across the runs. The handling fee was missed both times. The classifier lacked ordinary supporting facts, such as prior prices, the payable breakdown, and the visible checkbox state. The image-specific guidance had also been defined but omitted from the rendered prompt.

After the fix, two more runs detected **6/6 expected candidate instances**. Both benign controls, an upfront disclosed fee and an explicitly selected optional add-on, produced zero findings. All six checkout findings still required verification. This was a small development experiment on one repeated checkout and two controls. Its outcome leaves generalization unmeasured.

The revised checkout used **20,553–20,843 input tokens** and **1,737–2,001 output tokens** per run, across six provider attempts per run. Supporting context adds detector output and is repeated in each classifier prompt. The change adds no dedicated context-extraction call. A measured before-and-after token delta is unavailable here. The sample trace and controls can be reproduced using [the development trace command](experiments/trace_checkout.py).

The provider reported `gemini-3.5-flash-lite` on successful development trace responses for requests configured as `gemini-2.5-flash`. The client records both model identifiers. The provider-side cause is unknown. The historical benchmark also has no successful screenshot audits, so its results provide no screenshot performance estimate for the revised pipeline.

## Run locally

From the repository root with [uv](https://docs.astral.sh/uv/) and Python 3.14:

```bash
uv sync --locked --no-dev
uv run --locked --no-dev streamlit run app.py
```

Set `GEMINI_API_KEY` or `GOOGLE_API_KEY` in your environment or in a local `.env` file before analysis. The browser app can open and load a sample without a key. Submitting an audit without credentials shows a configuration error.

Paste up to 12,000 characters or upload screenshots in journey order. Select **Analyze Interface** to run an audit. The JSON download uses the completed report.

```bash
uv run --locked --no-dev python -m main text 'Only 2 items left! Offer expires in 05:00.'
uv run --locked --no-dev python -m main image samples/checkout1.png samples/checkout2.png samples/checkout3.png
```

Python callers can use `main.audit_text(text)` and `main.audit_images(image_paths)`. Each returns an `AuditReport` or raises `AuditError` for handled failures.

### Safe screenshot uploads

| Limit | Maximum |
| --- | --- |
| Static PNG, JPEG or WebP screenshots | 5 |
| Raw file size per screenshot | 5 MiB |
| Combined raw file size | 20 MiB |
| Width and height | 4,096 pixels each |
| Total pixels per screenshot | 12,000,000 |

File format is determined from actual bytes. The loader bounds reads and dimensions, checks file integrity, and rejects unsupported, animated, corrupt, truncated, or oversized images before any model request. The vision model receives the original bytes in the supplied order. Streamlit uses generated filenames in a private temporary directory and deletes the copies after processing.

### Offline checks

The release checkout passed 188 offline tests with the optional evaluation dependency RAGAS available. Standard tests use mocked provider calls. Install optional evaluation tooling as described in [evaluation/README.md](evaluation/README.md) to exercise the advanced evaluation tests.

```bash
uv sync --locked
uv run --locked python -m pytest -q
```

## Streamlit Community Cloud

1. Push the reviewed repository to GitHub. In [Streamlit Community Cloud](https://share.streamlit.io/), choose **Create app** and select your repository.
2. Set **Branch** to `main` and **Main file path** to `app.py`. In **Advanced settings**, select **Python 3.14**. Community Cloud reads the root `uv.lock` and installs dependencies with uv.
3. Add one top-level secret in **Advanced settings → Secrets**, using your real key there.

   ```toml
   GEMINI_API_KEY = "<your Gemini API key>"
   ```

4. Deploy, open **Settings → Sharing**, and choose **Only specific people can view this app** for a controlled demo. Invite reviewers and check the synthetic sample. A public app uses the owner's provider quota for every audit. Start with invited access, a dedicated API project and key, and provider-side quota or budget alerts where available. Alerts alone do not enforce a spending cap.

The lockfile retains `langchain-chroma` for historical evaluation workflows. The app starts without a Chroma database. Local production setup can skip the test dependency group with `--no-dev`.

Official setup references: [deploy an app](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy), [dependencies](https://docs.streamlit.io/deploy/concepts/dependencies), [secrets](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management), and [app sharing](https://docs.streamlit.io/deploy/streamlit-community-cloud/share-your-app).

## Legal and privacy

This is a screening tool. Findings identify potential issues and carry no determination of legal compliance. For legal interpretation, consult the [official CCPA Guidelines, 2023](https://consumeraffairs.gov.in/public/upload/files/The%20Guidelines%20for%20Prevention%20and%20Regulation%20of%20Dark%20Patterns%2C%202023_1732705993.pdf) and seek qualified advice.

Analysis sends submitted text and original screenshot bytes, including any embedded metadata, to Google Gemini. Remove personal information, credentials, payment details, and other sensitive material before submission. Streamlit buffers uploads during selection. Completed reports stay in server memory for the current Streamlit session, and downloaded JSON can contain excerpts of the submitted evidence.
