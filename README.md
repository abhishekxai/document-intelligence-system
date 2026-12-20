# Document Intelligence System

A Streamlit RAG app for chatting with documents, generating summaries, and comparing files with Groq's `openai/gpt-oss-120b` model. Upload `.txt`, `.pdf`, `.md`, `.docx`, `.xlsx`, or `.csv` files in the sidebar.

## Run locally on Windows

With [uv](https://docs.astral.sh/uv/) installed, open PowerShell in this folder and run the following commands.

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

With Python 3.12 already installed, you can use `python -m venv .venv` and `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` for the first two steps.

Save your keys in a `.env` file next to `app.py`. `.ENV` is also accepted.

```dotenv
GROQ_API_KEY=your-groq-key
TAVILY_API_KEY=your-tavily-key
```

Groq powers the AI features. Tavily is optional and enables Web search in Chat. Server environment variables take precedence over values in the file. [Get a Groq API key](https://console.groq.com/keys) · [Get a Tavily API key](https://app.tavily.com/)

Open [Document Intelligence System](http://localhost:8501) and upload your files in the document library.

## Work with your files

- **Chat** searches your selected files with a local BM25 index and sends the most relevant passages to Groq. You can ask follow-up questions and inspect cited excerpts.
- **Web search** in Chat sends your question to Tavily and adds linked sources to the Groq answer. Turn it on to search with or without uploaded documents. [Tavily Search API](https://docs.tavily.com/documentation/api-reference/endpoint/search)
- **Summary** produces an overview, key points, and important figures or caveats for one file. Longer documents are summarized in sections before those notes are combined.
- **Compare** covers two to five files in a side-by-side Markdown table, followed by key agreements, differences, and gaps. You can enter a focus such as pricing, timelines, or policy changes.

Uploads and results are kept in the current Streamlit session. Updating the library starts a fresh conversation and clears analysis results so citations refer to the current files. Retrieval requires only your Groq key. Extracted text or intermediate notes are sent to Groq when you run an AI request, and the tokenizer downloads its vocabulary on first use.

## File and API limits

- Each upload can be up to 25 MB. PDFs need selectable text or a text layer from OCR. Unlock password-protected PDFs before upload.
- Word processing covers body paragraphs and tables. Excel sheets include cell contents and formula expressions. The app reads spreadsheet data as text.
- Large summaries and comparisons can take multiple Groq requests. If you reach a quota, retry the same action after it resets to reuse completed steps in your current session. [Groq rate limits](https://console.groq.com/docs/rate-limits)
