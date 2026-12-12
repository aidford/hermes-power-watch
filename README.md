# power-watch

![power-watch](docs/power-watch-hero.svg)

Know when the lights go out before they do. **power-watch** gives your [Hermes Agent](https://github.com/NousResearch/hermes-agent) the DTEK outage schedule for every address you care about, tells you whether there is power right now, reads your inverter, and warns you in chat half an hour before an outage.

<p align="center"><img src="docs/power-watch-chat.svg" width="560" alt="/power in Telegram"></p>

Agent tools:

- `power_schedule`: when there is no power today and tomorrow, per address.
- `power_now`: is there power right now by the schedule, and is an outage going on.
- `inverter_status`: mode (grid or battery), grid voltage, load, battery charge and current.

Plus the slash command `/power` (power and inverter now, no model call) and optional notifications before an outage.

Outage info is free here on purpose: knowing when the lights go out is basic resilience, not a paid feature.

## Install

```bash
hermes plugins install https://github.com/aidford/hermes-power-watch
hermes plugins doctor power-watch
hermes plugins enable power-watch      # restart the gateway afterwards
```

## Settings (`plugins.entries.power-watch.settings` in `config.yaml`)

```yaml
places:
  - {id: home, label: "Дом", profiles: [me], provider: dtek, region: dnem,
     city: "м. Дніпро", street: "вул. Прикладна", house: "1", group: GPV1.1, transport: ssh_browser, ssh_host: mypc}
inverters:
  - {id: inv, label: "Инвертор", place: home, profiles: [me], adapter: ssh_text,
     ssh_host: inverter-pc, command: "home 'inverter'", format: home-cli}
recipients: {me: ["telegram:<chat id>"]}
notify: false
```

- `region`: a DTEK regional site (`oem`, `dnem`, `kem`, `krem`, `dem`), or `site` with the address of one. `city`,
  `street` and `house` are written as on the DTEK site. `group` is your queue, used when the site does not return one.
- `transport`: `direct` (plain HTTP from the Hermes box) or `ssh_browser` (headless Edge on a Windows machine over ssh,
  for sites behind bot protection, such as `dnem`).
- Tested on `oem` (direct) and `dnem` (through the browser). `kem`, `krem` and `dem` run on the same DTEK engine but
  have not been tested.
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

---

**По-русски.** Плагин Гермеса: графики отключений света ДТЭК по любым адресам, что со светом сейчас, показания
инвертора, команда `/power` и уведомления перед отключением. Информация о свете бесплатна: это базовая
незламність. Настройки и примеры выше.

License: MIT.
