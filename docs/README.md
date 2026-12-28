# All documents

[Front page](../README.md)

## Read or print

| Guide | What it is for |
|---|---|
| [Getting started](Getting-started.pdf) | From nothing to the first scan, one step at a time, with pictures |
| [Full guide](Full-guide.pdf) | The control screen, every command and connector, updates, undoing changes, removing it, common problems |
| [What's new in 1.1.2](Whats-new-1.1.2.pdf) | For people coming from v1 or v1.1, with the one step to take |

## Pages on GitHub

| Page | What it is for |
|---|---|
| [Setup](../SETUP.md) | The first run, passwords, connectors, links to devices, when something goes wrong |
| [Things to ask](../RECIPES.md) | Examples of what to type |
| [Ways into the network](../ENVIRONMENT.md) | Each kind of way in, what it is good for and how to switch it on |
| [Security](../SECURITY.md) | Where passwords are, what Claude sees, what can change, how to report a problem |
| [Connectors](../connectors/README.md) | One page for each kind of device |
| [Operating prompts](../prompts/README.md) | What `/first-scan`, `/maps`, `/reach` and the others are told to do |
| [Contributing](../CONTRIBUTING.md) | How to help |
| [License](../LICENSE) | Free to use, change and share, never for sale |

## How the guides are made

The pictures come from `python docs/make_pictures.py`, the PDFs from `python docs/make_pdfs.py`. The
version, commands, connectors and steps are in [facts.json](facts.json). Both scripts need
[Playwright for Python](https://playwright.dev/python/) and Edge or Chrome; the PDFs also need
PyMuPDF, and the pictures need Node.js.
