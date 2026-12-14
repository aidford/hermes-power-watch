# power-watch

![power-watch](docs/power-watch-hero.svg)

Know when the lights go out before they do. **power-watch** gives your [Hermes Agent](https://github.com/NousResearch/hermes-agent) the DTEK outage schedule for every address you care about, tells you whether there is power right now, reads your inverter, and warns you in chat half an hour before an outage.

<p align="center"><img src="docs/power-watch-chat.svg" width="560" alt="/power in Telegram"></p>

Agent tools:

- `power_schedule`: when there is no power today and tomorrow, per address.
- `power_now`: is there power right now by the schedule, and is an outage going on.
- `inverter_status`: mode (grid or battery), grid voltage, load, battery charge and current.

The bot's replies are in Russian for now; English is welcome as a pull request.

Plus the slash command `/power` (power and inverter now, no model call) and optional notifications before an outage.

Outage info is free here on purpose: knowing when the lights go out is basic resilience, not a paid feature.

## Install

```bash
hermes plugins install https://github.com/aidford/hermes-power-watch
hermes plugins doctor power-watch
hermes plugins enable power-watch      # restart the gateway afterwards
```

On Windows, Python needs the IANA time-zone database (`tzdata`) if it is not already available. Install it in the plugin runtime before use.

## Settings (`plugins.entries.power-watch.settings` in `config.yaml`)

```yaml
places:   # city, street and house exactly as on the DTEK site (in Ukrainian)
  - {id: home, label: "Home", profiles: [me], provider: dtek, region: oem,
     city: "м. Одеса", street: "вул. Прикладна", house: "1", group: GPV1.1, transport: direct}
inverters:
  - {id: inv, label: "Inverter", place: home, profiles: [me], adapter: ssh_text,
     ssh_host: inverter-pc, command: "home 'inverter'", format: home-cli}
recipients: {me: ["telegram:<chat id>"]}
notify: false
```

- `region`: a DTEK regional site (`oem`, `dnem`, `kem`, `krem`, `dem`), or `site` with the address of one. `city`,
  `street` and `house` are written as on the DTEK site. `group` is your queue, used when the site does not return one.
- `transport: direct` uses HTTP from the Hermes box. If a site does not permit access, use an authorized data source.
- Legacy `ssh_browser` requires a separately supplied, authorized `remote/eval.ps1`; it is not bundled and is unavailable in a fresh installation. The plugin retains the last known schedule and reports the failure.
- Historical direct testing was on `oem`; other sites are not verified by this release.
- `notify` is off by default: the plugin only answers questions until you turn it on. Quiet hours (23:00–07:00 by
  default) hold schedule changes until morning; only a low battery gets through at night.

## Notifications

Run a no-agent Hermes cron job with `run.py notify --person me`; whatever it prints goes to that person's addresses
from `recipients`. Other commands: `run.py show [place]`, `run.py refresh [place]`.

## Extending

A new power company (Yasno, for example) is a module in `providers/` with `fetch(place, settings)` and a line in
`providers/REGISTRY`. A new inverter is a module in `inverters/` with `read(inverter, settings)` and a line in its
`REGISTRY`.

## Ready-made assistant

This plugin comes from [Aidford](https://aidford.com/?utm_source=github&utm_medium=readme&utm_campaign=power-watch), a ready-made assistant built on Hermes Agent that connects to your computer, phone, home and tasks. If you'd rather not assemble Hermes yourself, start there. It is a private pilot for now.

License: MIT.
