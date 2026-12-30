# Learn Language with Texts

A comprehensive tool for language learning that implements various effective learning techniques including the Ilya Frank's Reading Method, audio mirroring, and ANKI cards integration (upcoming).

  ## Features

  - Split text into syntagmas (meaningful chunks that can be pronounced in one breath)
  - Automatic translation with context preservation
  - Multiple output formats (web page, PDF, raw JSON)
  - Customizable layout options:
    - Continuous format with translations
    - Side-by-side tabular format
    - Raw JSON format
    - Generation of audio files with TTS models, using customizable SSML templates
  - Comprehension questions related to the text (0-9 questions):
    - Interactive expandable/collapsible answers in web view
    - Included as a formatted section in PDF output

  - Detailed tracking of LLM usage metrics (input text length, input/output tokens)
  - Per-user usage thresholds and restrictions
  - Comprehensive usage statistics for administrators
  - Automatic prevention of threshold exceeding

  - Ilya Frank's Reading Method implementation
  - Audio materials for pronunciation mirroring
  - Interactive practice mode in the reader:
    - Type or dictate the current sentence in Turkish (Azure Speech `MAI-Transcribe-2.5`)
    - LLM-driven answer evaluation with highlighted correct and partly correct words, grammar/spelling notes, and missed word count
    - Repeat-after-me mirroring drill with configurable pause after each sentence
  - Comprehension questions with expandable answers to test understanding
  - ANKI cards integration (planned)

## TO DO

## Technologies Used


## Requirements


## Installation

1. Clone the repository:
```bash
git clone [repository-url]
cd learn_language_with_texts
```

2. Install dependencies:
```bash
pip install -e .
```

## Setup and Deployment

### Initial Setup
```bash
 python -m src.deploy.download_nlp
```

## Launching the FastAPI App

To start the FastAPI server on your Azure VM (or any Linux environment):

1. Ensure you have created and installed dependencies in your Python virtual environment named `.venv`.
2. If you get a "Permission denied" error, make the script executable:

```bash
chmod +x ./start_server.sh
```

3. Use the provided script to activate the virtual environment and launch the server:

```bash
./start_server.sh
```

This will:
- Activate the `.venv` virtual environment
- Start the FastAPI app with Uvicorn, listening on all interfaces at port 8000

You can then access the app at `http://<your-vm-ip>:8000/` from your browser.

## Usage

1. Start the application using the launch command above
2. Open your web browser and navigate to `http://localhost:8000`
3. Input your text in the source language
4. Select your desired output format and layout
5. Adjust the number of comprehension questions (0-9, default: 2)
6. Choose additional options like lemmatization if needed
7. Click "Go ahead" to process the text

## Project Structure

```
src/
├── api/            - FastAPI endpoints and utilities
├── data_classes/   - Core data structures
├── pdf_gen/        - PDF generation functionality
├── prompts/        - System prompts and templates
├── static/         - Web frontend assets
├── text_processing/- Text analysis and translation
└── tts/           - Text-to-speech functionality
```

## Screenshots

### Main Page
![Main Page](grafic/main_page.png)
*The application's main page where users can input text and select processing options.*

### Results Page
![Results Page](grafic/resutls_page.png)
*The results page displaying the processed bilingual text with translations and interactive comprehension questions with expandable answers.*

### Lemmatization Process
![Lemmatization](grafic/lemmatization.png)
*Visualization of the lemmatization process used for text analysis.*


## Contact

telegram: @dklmn

## Book annotation pipeline

Turns an Ilya Frank method book (markdown) into JSON: one file per paragraph per language.

```bash
python -m src.book_pipeline "data/input_texts/Ağlama gözlerim.md" --limit 8   # sample
python -m src.book_pipeline "data/input_texts/Ağlama gözlerim.md"             # whole book
```

Needs `AZURE_LLM_ENDPOINT` and `AZURE_LLM_KEY` in `.env`; `AZURE_LLM_MODEL` sets the deployment
(default `gpt-6.1-terra`). Answers are cached in `data/output/.cache`, so reruns only pay for what is missing.

Output layout:

```
data/output/<book>/ru/index.json   # all paragraphs: number, section, counts, preview, file (null if not generated)
data/output/<book>/ru/p0001.json   # {book, language, model, paragraph, sentences: [...]}
data/output/<book>/ru/vocabulary.json
data/output/<book>/en/...
```

`vocabulary.json` is a frequency list, most frequent lemma first. Each meaning of a lemma is its own
entry: `{id, lemma, sense, pos, meaning, expression, count, lemma_count, occurrences}`, where each
occurrence gives `paragraph`, `sentence_id`, `word_id` and `form`. Words in paragraph files point back
with `vocab_id`. It covers the paragraphs generated so far, so sense numbers can change until the
whole book is done.

Fields of each sentence:

| Field | Content |
|---|---|
| `text`, `words` | Turkish sentence; each word has offsets, `root`, `root_span` (offsets in `text`, for highlighting), `lemma`, `pos` |
| `translation`, `translation_words` | Russian: the book's own glosses. English: model translation |
| `alignment` | groups `{tr: [word ids], tgt: [translation word ids], note}`, one-to-one up to many-to-many |
| `grammar` | `{topic_id, word_ids, form}`; `topic_id` matches `grammer_rules/<topic_id>_<lang>.json` |
| `comments` | `{word_ids, text, source}`; `source` is `book` or `model` |
| `issues` | present only when something needs a manual look |

## Voiceover

```bash
python -m src.book_pipeline.tts "data/output/Ağlama gözlerim"
```

One mp3 per processed paragraph, one voice per sentence: Ahmet narrates, and each speaker in direct speech
gets another voice (`audio/cast.json`; edit it to recast). Word timings next to each mp3 drive the reading
cursor on the site. Needs `SPEECH_KEY` and the Azure LLM settings in `.env`. Rebuild the site afterwards.

## Reader site (GitHub Pages)

```bash
make reader        # build the site and serve it at http://localhost:8000
make site          # only build: site/ + data/output/ + grammer_rules/ -> docs/
make serve         # only serve (PORT=8080 for another port)
```

Edit the app in `site/`; `docs/` is generated and rebuilt from scratch. To publish, commit `docs/` and in the
repository settings choose Pages → Deploy from a branch → the branch and `/docs`.

## Practice mode

The **Practice** button next to **Grammar** works on the sentence under the reading cursor:

- Write it in Turkish, or press **Speak** and say it: repeat the sentence, or translate it with the Turkish
  hidden. **Evaluate** marks correct words and expressions (synonyms count) and partly correct ones (right
  root, wrong grammar or spelling; click one to see why), and counts the missed ones.
- While the panel is open, **Play** pauses after each sentence so that you can repeat it. The pause length
  is chosen in the panel; typing or recording stops the countdown.

It needs the local server started by `make serve`, so the button is not shown on GitHub Pages. The server has
no login and listens on this computer only. It uses `AZURE_LLM_*` for evaluation and `SPEECH_KEY`
(`SPEECH_REGION`, default `westeurope`) for speech to text; `AZURE_STT_MODEL` overrides `MAI-Transcribe-2.5`.
