# Proposal

## Why

A live SatDump GOES-East HRIT receiver already writes about 5.5 GB/day of imagery and data to disk (151 GB / 114k files so far, of which about 28k are ABI image PNGs). The only way to see any of it is to browse the folders by hand. A web app that shows the latest imagery and the receiver's health makes that data viewable now on the LAN, and is the foundation for a public site later.

## What Changes

- New Python web application (FastAPI, server-rendered pages) packaged as a Docker image and run with Docker Compose.
- An ingest worker that watches the SatDump output directory, mounted read-only, and indexes GOES image products in SQLite (satellite, sector, scan time, band or composite, when received).
  - Scans arrive gradually and are often partial. Each image file becomes visible once it has been fully written; a scan is never assumed to be complete.
- Generation of web-sized derivatives (thumbnail and display-size image) into a separate cache volume, because the original full-disk PNGs are 10–42 MB each.
- Indexing of the existing archive on first run (backfill, newest first), then continuous indexing of new and late-arriving files. It never removes index entries in bulk when the data directory looks missing or empty.
- Web pages:
  - The latest image for each satellite, sector and product.
  - Browsing past scans by time and product.
  - Opening the full-resolution original.
  - Stable, versioned URLs that are safe to cache and bookmark.
- A receiver status panel that reads SatDump's built-in HTTP API (lock state, SNR, BER) and shows when data was last received for each satellite and sector.
- Configuration through environment variables (data path, cache path, database path, SatDump status URL, listen address, and similar), with sensible defaults.

Out of scope for this change: EMWIN text and images, DCS gauge data, L2 products, retention or deleting source data, authentication, CDN or public hosting optimizations, animations and loops, zoomable tiles.

## Capabilities

### New Capabilities

- `imagery-ingest`: Finds GOES image files written by SatDump, indexes them as they become fully written, and generates web-sized derivatives, both for the existing archive and for new or late files. It protects the index against a missing or empty data mount.
- `imagery-viewer`: Web pages and endpoints for viewing the latest imagery and browsing historical scans by satellite, sector, product and time, with stable, cacheable URLs.
- `receiver-status`: Shows the live SatDump decoder state and how recently data was received for each satellite and sector.
- `app-configuration`: Environment-based configuration and containerized deployment (Docker image, Compose, read-only data mount, persistent cache and database volume, health checks).

### Modified Capabilities

None (no existing specs).

## Impact

- New codebase in this repo: Python package, Dockerfile, `docker-compose.yml`, and tests.
- Dependencies: FastAPI, Uvicorn, Jinja2, Pillow, pydantic-settings, and httpx for the status API. SQLite through the standard library.
- Host:
  - Needs read access to `~/live_output` and network access to SatDump's `:8080` status endpoint.
  - Uses extra disk for the derivative cache, which is small compared to the source data.
  - A first-run backfill reads about 150 GB and decodes about 28k PNGs. That takes hours of CPU and adds disk I/O on the same host as the live SatDump receiver.
- SatDump's output and configuration (`~/run_satdump.sh`) are not changed.
