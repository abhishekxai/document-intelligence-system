# Document Intelligence System

DocIntel is a local web app for chatting with documents, generating summaries, and comparing files with Anthropic's Claude Haiku 5.5 (`claude-haiku-5-5`). A Starlette API serves the HTML, CSS, and JavaScript workspace through Uvicorn. The animated light beam, pointer overlays, and fonts are bundled in `static/` from the supplied design reference. No frontend build is required.

Developed by [Abhishek Yadav](https://github.com/abhishekxai).

## Run locally on Windows

With [uv](https://docs.astral.sh/uv/) installed, open PowerShell in this folder and run the following commands.

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

With Python 3.12 already installed, you can use `python -m venv .venv` and `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` for the first two steps.

Save your keys in a `.env` file next to `app.py`. `.ENV` is also accepted.

```dotenv
ANTHROPIC_API_KEY=your-anthropic-key
TAVILY_API_KEY=your-tavily-key
```

Claude powers the AI features. Tavily is optional and enables Web search in Chat. Server environment variables take precedence over values in the file. [Get an Anthropic API key](https://platform.claude.com/settings/keys) · [Get a Tavily API key](https://app.tavily.com/)

Restart the server after changing keys. Open [DocIntel](http://127.0.0.1:8501) and drop files onto the page or choose **Upload documents**. Supported formats are PDF, DOCX, XLSX, CSV, TXT, and Markdown (.md). Use **Library** to review or remove files. The pause button stops the ambient animation, which also respects your system's reduced motion setting.

## Work with your files

- **Chat** uses local BM25 retrieval with a boost for adjacent terms such as full names. Choose documents in the message box and ask a question. Use the source button below a reply to inspect evidence. For list requests, the app reads selected passages in order up to 32,000 evidence tokens and asks for a smaller selection if necessary. Use the expand button for a full-page conversation and Escape to return.
- **Web search** in Chat sends your question to Tavily and adds linked sources to Claude's answer. Turn it on to search with or without uploaded documents. [Tavily Search API](https://docs.tavily.com/documentation/api-reference/endpoint/search)
- **Summary** starts with the main finding, followed by up to five key points. Supporting passages are available through the source button. Longer documents are summarized in sections before those notes are combined.
- **How it works** shows an animated diagram of the retrieval pipeline, from uploaded file to cited answer. Select a step to jump to it.
- **Compare** covers two to five files in a side-by-side Markdown table, followed by key agreements, differences, and gaps. You can enter a focus such as pricing, timelines, or policy changes.

Chat, summaries, and comparisons stream into the workspace as Claude writes. While you wait, each step appears as it happens: searching files, searching the web, reading passages, and thinking. Large files show which part is being read. Repeating an unchanged summary or comparison reuses the stored result. The API also supports ordinary JSON responses for clients that omit the `Accept: application/x-ndjson` request header.

The local server keeps parsed documents, chat history, and cached analysis in memory. The browser stores a session identifier in tab session storage. Reloading restores the library and chat. Summary and comparison views reset on reload. Sessions expire after two idle hours and are removed on the next API request or server shutdown. Run one server process on the loopback address.

Updating the library starts a fresh conversation and clears analysis results so citations refer to the current files. Local retrieval needs no API key. The tokenizer downloads its vocabulary on first use. Running analysis sends your prompt, relevant extracted text or intermediate notes, and recent chat context when applicable to Anthropic.

## Deploy on Render

[Open the Render setup page](https://render.com/deploy?repo=https://github.com/abhishekxai/document-intelligence-system) and sign in. Render reads `render.yaml` and asks for two values:

- `ANTHROPIC_API_KEY` for the AI features.
- `TAVILY_API_KEY` for Web search.

The hosted site is public and every visitor uses your API credits, so set a spending limit in the Claude Console. Hosted copies allow 20 AI requests per visitor per hour and 200 per day in total. Change these with the `VISITOR_HOURLY_LIMIT` and `DAILY_LIMIT` environment variables. The counts reset when the server restarts, and one request on a large file can make several Claude calls. The free plan sleeps after 15 minutes without traffic, which clears documents and chats. Keep the service at one instance because sessions are held in memory. Local copies have no usage limits.

## File and API limits

- Each upload can be up to 25 MB. PDFs need selectable text or a text layer from OCR. Unlock password-protected PDFs before upload.
- Word processing covers body paragraphs and tables. Excel sheets include cell contents and formula expressions. The app reads spreadsheet data as text.
- Large summaries and comparisons can take multiple Claude requests. If you reach a rate limit, retry the same action after it resets to reuse completed steps in your current session. [Claude API rate limits](https://platform.claude.com/docs/en/api/rate-limits)

## Tests

Run `.\.venv\Scripts\python.exe -m unittest -v` from the project folder. The tests use the real parsers and retrieval index with simulated external services.
