<h1 align="center"><img src="src-serpens/icons/tagfile.png" width="40" alt=""> Tagfile</h1>

<p align="center">
  <a href="https://github.com/joker20020/tagfile/stargazers"><img src="https://img.shields.io/github/stars/joker20020/tagfile?style=flat&amp;logo=github&amp;label=Stars&amp;color=e3a008" alt="GitHub stars"></a>
  <a href="https://github.com/joker20020/tagfile/releases/latest"><img src="https://img.shields.io/github/v/release/joker20020/tagfile?style=flat&amp;label=Release&amp;color=087d6b" alt="Latest release"></a>
  <a href="https://github.com/joker20020/tagfile/releases"><img src="https://img.shields.io/github/downloads/joker20020/tagfile/total?style=flat&amp;label=Downloads&amp;color=2563eb" alt="Total release asset downloads"></a>
</p>

<p align="center"><strong>Find files by what you remember. Try <code>+coast +cover</code> for that seaside cover photo.</strong></p>

<p align="center">
  <a href="https://github.com/joker20020/tagfile/releases/download/v0.3.10/tagfile-0.3.10-brownfield-setup.exe"><strong>Download for Windows 11 x64</strong></a> ·
  <a href="https://github.com/joker20020/tagfile/releases/download/v0.3.10/tagfile-0.3.10-brownfield-amd64.deb">Ubuntu 24.04 x64</a> ·
  <a href="docs/examples/Coast.zip?raw=true">Try the sample files</a> ·
  <a href="README.md">简体中文</a>
</p>

Tagfile is a local file manager for the folders you already use. Tag photos, notes and videos by project, subject or status. One photo can belong to a trip, a collection of coastal scenes and a shortlist of covers without making three copies.

![A search for +coast in Tagfile finds a lighthouse image and the trip notes. The preview shows the image alongside its tags and publishing status.](docs/images/preview-en.png)

**[What’s new in v0.3.10](https://github.com/joker20020/tagfile/releases/tag/v0.3.10)** · Smaller indexes, resumable scans, folder tag filters and cleanup rules you can preview.

## Find the lighthouse

The app starts in Chinese. Press `Ctrl+,` and choose **外观 → 界面语言 → English** to switch languages.

[Download Coast.zip](docs/examples/Coast.zip?raw=true) and extract it. In Tagfile, click **Open folder** and select the `Coast` folder containing `DSC_0427.jpg`. The sample includes an AI-generated illustration, two Markdown files and a CSV shot list. You can do the whole exercise offline.

1. **Tag the image.** Select `DSC_0427.jpg` and press `Alt+Enter`. Enter `coast,cover` in the tags box and click **Add**.
2. **Connect the notes.** Select `Notes.md` and add just `coast`. Both files stay where they are.
3. **Find the cover.** Press `Ctrl+F`, enter `+coast` and press Enter. You'll see both files. Search again for `+coast +cover` to narrow the results to the lighthouse.

Need a shortlist of covers ready to publish? Under **Custom fields**, enter `Status` as the field name and `Ready` as the value. Click **Save field**. Now try `+cover Status:Ready`.

| Find | Search |
| --- | --- |
| JPEGs tagged coast | `+coast type:jpg` |
| Cover candidates excluding drafts | `+cover -draft` |
| Files still waiting for tags | `untagged` |

## Pick on the left, collect on the right

Turn on **Dual pane**. Browse your library on the left and open your project on the right. Drag a selection across to copy it. Press `F6` to switch panes or enable **Search all workspaces** to look across projects.

![Tagfile in dark mode with tagged files in the Coast workspace on the left and the Coast Journal project folders on the right](docs/images/tiles-en.png)

- **Keep an external drive in the loop.** Use **Add link** to browse a folder in place. You can still browse its saved directory tree while the drive is offline. Reconnect it to open the originals.
- **Review a collection.** Preview Markdown, images, audio and video. Add status or due dates as custom fields and show them as resizable columns.
- **Work on another computer.** Connect two Tagfile devices over a LAN or a [self-hosted Docker relay](deploy/relay/README.md). Choose which directories to download, transfer changed blocks and resume interrupted transfers.
- **Get optional AI suggestions.** Select a file and open **AI analysis** to suggest tags and fields with your own model. For videos, choose a clip and review sampled frames. Remote models receive the content you approve. Review suggestions individually by default or authorize automatic updates for specific folders.

## Manage large folders

- Browse tags by frequency in the current folder. Include subfolders and click a tag to filter the entire tree.
- Check index size and entry counts under **Workspaces**. You can opt in to excluding development folders from search and folder tags. Files stay on disk and sync settings stay the same.
- Preview old logs and caches with **Auto cleanup** before scheduling a scan. Choose a preset or import YAML rules. Cleanup moves files to trash by default. Permanent deletion requires a separate choice for each rule.

## Bring your own folders

Each workspace is a folder on disk. Tagfile creates a `.tagfile` directory inside it to store workspace data. Keep that directory in your backups. Removing a workspace from the app leaves your files in place.

For a first install, use the Brownfield downloads at the top. To upgrade, use **Settings → App updates** or pick your existing mode on the [Releases page](https://github.com/joker20020/tagfile/releases/latest).

[Releases](https://github.com/joker20020/tagfile/releases) · [User guide (中文)](docs/guide.md) · [Build from source (中文)](docs/development.md) · [Architecture (中文)](docs/architecture.md)

If Tagfile helped you find something, give it a **Star**. Still losing track of a particular kind of file? [Open an issue](https://github.com/joker20020/tagfile/issues) and tell us which clues you remember.
