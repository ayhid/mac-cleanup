# Intel (x86_64)

- Homebrew prefix is normally `/usr/local`, which also holds files from other installers. Only act on what `brew` reports; everything else there is report only.
- Docker Desktop's disk image: `~/Library/Containers/com.docker.docker/Data/vms/0/data/Docker.raw`. Shrink it by removing data inside Docker, then `docker run --privileged --pid=host docker/desktop-reclaim-space`. Lowering the disk limit erases it.
- Old simulator runtimes can be large. Newer Xcode releases are Apple Silicon only, so keep a runtime the installed Xcode still needs: it may not be downloadable again.
- Leftovers of removed tools in `/usr/local` (broken links, unknown folders) are for manual review.
