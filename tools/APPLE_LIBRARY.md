# Apple Music / iTunes in Dumont Karaoke Maker

Added 2026-12-08. Search databases on New track now also searches iTunes Store and the local downloaded library, and opens the Apple Music / iTunes audio pane. The same picker is on a track's Start page and in the USDB take form.

Store search uses Apple's public iTunes Search API. Price, currency, duration and a purchase link are shown. Purchase opens the Apple-hosted track URL with app=itunes; account login, checkout and downloading remain in Apple's app. The maker does not transact or download full audio from the public catalog API. No preview audio is used as a source.

The Purchased and downloaded — refresh button rescans local files. A matching downloaded track offers Use purchased track. Match uses the file's public cnID tag, or exact normalized artist/title/album plus duration within 2 s. The local library works independently of the store network response.

Configuration: webapp/apple_library.json contains media roots in WSL paths and store_country. Initial root is the existing Windows Apple Music Media folder; initial country kz was verified from the downloaded purchase's storefront and Apple's lookup response. No account credentials or Apple library database are accessed.

Reader: tools/apple_library.py. Supports local M4A, MP3, FLAC, WAV, AIF/AIFF, ALAC; protected M4P is shown as unavailable. Files are addressed through opaque IDs restricted to configured roots. Symlinks escaping roots are excluded. Metadata probes cache by size/mtime; every search rescans for new downloads.

Import keeps the exact source file in source/, decodes a temporary PCM WAV, and only after success archives the old Original WAV/FLAC and replaces it. Failed decoding preserves previous audio. Review status is reset. Library originals are never modified.

Validation: 3 integration tests in tools/test_apple_library.py pass (metadata/refresh/path bounds, exact-source import/backups/decode failure, purchase link/local matching). Python and JavaScript syntax checked. Real library: 15 downloaded tracks. Real Store lookup/search identified Lost In Sleep and matched its cnID. Browser: Search databases, price/local status, Use purchased track, Create track; imported Modesty Beast - Lost In Sleep, English, with no lyric/timing/render jobs. Source M4A SHA-256 matches; PCM WAV is stereo 44.1 kHz, about 177.38 s. No payment initiated.

Before-change backups: backups/apple-library-20261208/.
