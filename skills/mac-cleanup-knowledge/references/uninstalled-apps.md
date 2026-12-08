# Is an app really uninstalled?

Missing from `/Applications` is not enough. The scanner treats data as a leftover only when all of these hold:

1. No app bundle in `/Applications`, `~/Applications`, `/System/Applications` or anywhere Spotlight knows has that bundle id.
2. No installed app, helper or extension shares the vendor prefix (`com.vendor.*`).
3. It is not Apple's (`com.apple.*`).
4. Nothing inside it changed within the stale period.

Before approving, also consider: command-line tools and background agents have bundle-style names without any `.app`; apps on an unmounted external drive look uninstalled; a reinstall would want its old settings back. Check LaunchAgents and running processes when in doubt.
