# Greenwatch

Python command-line pipeline for locating public environmental claims, collecting related website/PDF content and preparing a prioritized review report. It combines extraction rules, heuristic scoring and a configurable LLM provider for semantic review.

The output identifies claims for human review. A risk score or model response is not a finding of legal non-compliance or proof of greenwashing.

Technical manual: [Español](docs/PIPELINE.es.md).

## Pipeline

| Step | Script | Main output |
| --- | --- | --- |
| Discover company candidates | [discover_companies.py](discover_companies.py) | `output/company_candidates.csv` |
| Discover relevant pages and documents | [discover_relevant_assets.py](discover_relevant_assets.py) | `output/relevant_assets.csv` and JSON |
| Extract content and candidate claims | [analyze_assets.py](analyze_assets.py) | `output/analyzed_assets.csv`, claim candidates and extraction context |
| Apply heuristic risk rules | [score_risk.py](score_risk.py) | Claim scores and company summaries |
| Review prioritized claims semantically | [semantic_evaluate_claims.py](semantic_evaluate_claims.py) | Semantic reviews, summaries and a local cache |
| Assemble the report | [build_final_report.py](build_final_report.py) | `output/final_report.csv` |

The code uses Requests, Beautiful Soup, pypdf, truststore and python-dotenv. Zyte is an optional extraction fallback. Semantic review supports OpenAI or Gemini through HTTP requests. This repository is a CLI prototype; it is not the separately hosted Greenwatch web application.

## Prepare a local run

Python 3.13 is the documented reference version. The repository currently has no dependency manifest or version lock, so the commands below install the libraries imported by the scripts rather than reproduce a validated pinned environment.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install requests beautifulsoup4 truststore pypdf python-dotenv
mkdir -p input
```

Create `input/seeds.csv` with the columns `sector,location` and the search criteria for the intended run. The input directory is intentionally ignored by Git.

Set provider configuration in a local `.env`, which is also ignored:

```dotenv
ZYTE_API_KEY=
LLM_PROVIDER=openai
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4o-mini
```

For Gemini, select `LLM_PROVIDER=gemini` and provide `GEMINI_API_KEY` and `GEMINI_MODEL` instead. Model names are configurable; the defaults in the source are not a guarantee of current provider availability. Zyte credentials are needed only when using that fallback.

The existing shell runner loads `.env`, uses `.venv/bin/python` and invokes the six scripts in order:

```sh
bash run_greenwatch_with_report.sh
```

A run makes network requests and can consume provider quota. `TEST_MODE` in discovery reduces the search volume; it is not an offline mode. There is no bundled offline demonstration dataset.

## Data and results

Each stage reads the previous stage's CSV/JSON outputs. Extraction context and debugging files can be written under `output/`; the final report combines source URLs, extracted claims, heuristic results and semantic summaries. The pipeline does not send commercial outreach messages.

`input/`, `output/`, `.env` and `.venv` are excluded by [.gitignore](.gitignore). Keep credentials and operational datasets out of commits.

## Current limits

Search results and website/PDF extraction depend on external content and services. Heuristics and model judgments require manual review, and missing evidence from the selected pages does not prove that evidence does not exist. Batch limits and timeouts are module-level settings. There is no automated regression suite or CI workflow in this repository; [test_fetch.py](test_fetch.py) is a manual network diagnostic, not an offline unit test.

## Rights and reuse

No general open-source licence has been granted for the application code. Existing file-specific licences, third-party terms and rights under applicable law or GitHub's terms remain unaffected. Contact the maintainer about additional reuse permissions.
