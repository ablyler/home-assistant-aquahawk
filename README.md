# AquaHawk for Home Assistant

[![GitHub Release][releases-shield]][releases]
[![Home Assistant Marketplace][marketplace-badge]][marketplace-repository]

Track daily and yearly water usage from AquaHawk in Home Assistant.

## Installation

### Install with Marketplace

Home Assistant 2026.11 and later include [Marketplace][marketplace].
Sign in as an administrator and connect GitHub if prompted.

[![Open AquaHawk in Marketplace][marketplace-repository-badge]][marketplace-repository]

You can also open **Settings → Marketplace** and search for **AquaHawk**.
If it isn't listed, select **Add from link**, paste
`https://github.com/ablyler/home-assistant-aquahawk` into **GitHub link**
and select **Add**. Choose **Integration** if prompted.

Open **AquaHawk**, select **Install**, review the version and community
warning, then confirm **Install**. Restart if prompted and
[configure AquaHawk](#configure-aquahawk).

Install future releases under **Settings → Updates**, then restart Home
Assistant to apply the update.

### Older Home Assistant versions

On versions before 2026.11 with [HACS][hacs] installed, search for
**AquaHawk** in HACS, select **Download**, then restart Home Assistant
and [configure AquaHawk](#configure-aquahawk).

If you already installed AquaHawk through HACS, Marketplace migrates it
automatically when you upgrade Home Assistant to 2026.11 or later.

### Manual installation

1. Clone this repository or download and extract the [latest release][releases].
2. Copy `custom_components/aquahawk` into the `custom_components` folder
   alongside your Home Assistant `configuration.yaml`.
3. Restart Home Assistant and [configure AquaHawk](#configure-aquahawk).

To update manually, replace the `aquahawk` folder with the new version
and restart Home Assistant.

## Configure AquaHawk

If setup hasn't opened automatically, use the button below or go to
**Settings → Devices & services → Add integration** and search for **AquaHawk**.

[![Add AquaHawk][add-integration-badge]][add-integration]

Enter your water account number, AquaHawk hostname (for example,
`city.aquahawk.us`), username and password.

## Known issues

Water meters report to AquaHawk infrequently, so readings can lag by several
hours or even a day.

## Supported entities

AquaHawk creates two water usage sensors.

| Platform | Description                       |
| -------- | --------------------------------- |
| `sensor` | Sensor for water usage today.     |
| `sensor` | Sensor for water usage this year. |

## Energy dashboard

Go to **Settings → Dashboards → Energy**, select **Add Water Source**,
then choose **AquaHawk Yearly** for your account. The daily sensor won't
work correctly here.

## Troubleshooting

Open the logs and select **Load Full Home Assistant Log** to see debug
messages. If you [open an issue][issue], remove account details and
credentials from any logs you share.

[![Home Assistant Logs][ha-logs-badge]][ha-logs]

To enable debug logging without repeating setup, open the following action.

[![Logging service][ha-service-badge]][ha-service]

In YAML mode, paste the following and run the action.

```yaml
service: logger.set_level
data:
  custom_components.aquahawk: DEBUG
```

To enable debug logging at startup, add the following to
`configuration.yaml`. If you already have a `logger` section, merge the
AquaHawk entry into its `logs` section.

```yaml
logger:
  logs:
    custom_components.aquahawk: debug
```

Home Assistant needs to be restarted after this change.

## Notice

AquaHawk and other names are trademarks of their respective owners.

[add-integration]: https://my.home-assistant.io/redirect/config_flow_start?domain=aquahawk
[add-integration-badge]: https://my.home-assistant.io/badges/config_flow_start.svg
[issue]: https://github.com/ablyler/home-assistant-aquahawk/issues/new?assignees=&labels=&template=issue.md
[hacs]: https://www.hacs.xyz/
[marketplace]: https://www.home-assistant.io/integrations/marketplace/
[marketplace-badge]: https://img.shields.io/badge/Home_Assistant-Marketplace-blue.svg?style=flat
[marketplace-repository]: https://my.home-assistant.io/redirect/marketplace_repository/?owner=ablyler&repository=home-assistant-aquahawk&category=integration
[marketplace-repository-badge]: https://my.home-assistant.io/badges/marketplace_repository.svg
[ha-logs]: https://my.home-assistant.io/redirect/logs
[ha-logs-badge]: https://my.home-assistant.io/badges/logs.svg
[ha-service]: https://my.home-assistant.io/redirect/developer_call_service/?service=logger.set_level
[ha-service-badge]: https://my.home-assistant.io/badges/developer_call_service.svg
[releases-shield]: https://img.shields.io/github/release/ablyler/home-assistant-aquahawk.svg?style=flat
[releases]: https://github.com/ablyler/home-assistant-aquahawk/releases
