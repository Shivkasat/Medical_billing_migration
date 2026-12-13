# Product films — locked continuous camera style

The owner approved the 22-second billing sample on 13 December 2026. Use the same warm cream, deep green, restrained serif typography and smooth shared camera for the gallery. Do not add spins, exaggerated perspective, rapid zooms or hard layout cuts.

`source-footage/` preserves the real sample-shop recordings used to make the films. `film-cuts.json` records source in/out points, focus rectangles, captions and descriptions. They are not production customer data. Each video demonstrates only the actions in its recording; entry, preview and settings screens do not prove a save, delivery or completed reconciliation.

## Rebuild on Windows

Use Python 3.11 with the pinned `requirements.txt`, FFmpeg with libx264/AAC and Windows Georgia/Segoe UI fonts. Run from the repository root. Set `FFMPEG_BIN` to your installed executable if it is not on PATH. The original build machine also has a fallback binary in its ignored marketing capture tools directory.

```powershell
python -m pip install -r website/tools/requirements.txt
$env:FFMPEG_BIN = 'C:\path\to\ffmpeg.exe'
python website/tools/render-product-film.py
python website/tools/render-product-gallery.py dashboard inventory purchases reports print history ledger expenses reminders website
```

Run no more than two render processes simultaneously on the development laptop. Rendering does not publish or modify the public media. Outputs and proof sheets are under `backend/build/marketing-capture/classic-sample-v2` and `locked-gallery/MODULE`. The billing render includes the final original sound mix; the later final-review filename contains the same approved video stream with that mix.

Before publishing, review the individual proof sheets, decode each final file fully with FFmpeg and play/seek every clip through the actual website on desktop and mobile. Check title fit, media framing, clipping and aspect ratio. Keep the selected live video playing while testing another module. Retain old media outside Git for rollback.

After that visual review, `python website/tools/finish-product-gallery.py` aligns each module's air cues with its actual camera timing, fully decodes every final clip, backs up the old public gallery under the sibling `Mediverese-Test-Backups` folder and copies verified files/posters into public assets. `node website/tools/check-product-gallery.cjs` accepts `MEDIVERESE_CHECK_URL` and optionally `PLAYWRIGHT_CORE_PATH`; it checks all eleven picker entries at 1440px and 390px for poster loading, playback, seeking, Full HD dimensions, overflow and browser errors.

The homepage's main walkthrough and Billing use the approved billing film. The picker can present that story once, followed by the ten distinct module films. Copy reviewed MP4s and posters into `website/public/product/films`, rebuild the site with its production download variables, deploy to a preview branch, then publish the approved page to the production `main` branch. Native application files are unaffected by this marketing change.

Music and soft transitions are synthesized by the renderer. There is no downloaded music, voice cloning, paid generation API or stock asset subscription in this process. Do not claim a physical audio listening review from an automatic decode check.
