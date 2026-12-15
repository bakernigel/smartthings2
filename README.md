# smartthings2
New version of my Smartthings integration using OAuth. Replaces the core Smartthings integration.

## SmartThings v2.1.0

### What's Changed

#### New SmartThings Authentication
- Updated the authentication process to comply with the SmartThings API changes effective December 15, 2026.
- Based on the SmartThings integration included in Home Assistant Core 2026.12.2.
- Added Personal Access Token (PAT) based OAuth application registration.
- Added automatic OAuth access token renewal.
- Updated SSE subscription handling and automatic reconnection.
- Retained existing custom Samsung appliance capabilities, commands and entities.

#### Home Assistant Compatibility
- Updated deprecated climate entity properties to use the new native temperature properties.
- Replaced deprecated `DeviceInfo.update()` calls.
- Resolved all ten SmartThings-related deprecation warnings identified during testing.
- Maintained compatibility with existing entity IDs, automations, scripts and dashboards.

### Important — Migration Required

Due to the SmartThings authentication changes, existing users migrating from v2.0.16 or earlier must reconfigure the integration.

1. Create a Home Assistant backup.
2. Subscribe to the SmartThings Developer Plan.
3. Generate a Personal Access Token with the required permissions.
4. Remove the existing SmartThings integration entry.
5. Install v2.0.18 and restart Home Assistant.
6. Add the SmartThings integration again using the new authentication process.

Existing entity IDs should be retained when the integration is reconfigured.

### Useful Links

- [SmartThings authentication changes announcement](https://community.smartthings.com/t/changes-to-the-smartthings-integration-for-home-assistant-what-s-happening-and-what-you-need-to-do/311942)
- [SmartThings Developer Portal](https://developer.smartthings.com/)
- [Generate a Personal Access Token](https://account.smartthings.com/tokens)
- [Home Assistant SmartThings documentation](https://www.home-assistant.io/integrations/smartthings/)

<b> Previously installed versions of Smartthings integration must be deleted before installing this integration <b>

![logo](https://brands.home-assistant.io/_/smartthings/logo@2x.png)

__A Home Assistant custom Integration for SmartThings.__

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?category=integration&repository=smartthings2&owner=bakernigel)

## __Installation Using HACS__
- Backup your existing HA
- Delete any existing Smarthings integration
- Delete any custom Smarthings installations from HACS
- Restart Home Assistant
- Download the custom SmartThings integration from the HACS custom repository using the button above
- Restart Home Assistant
- Install the Smartthings integration using Settings -> Devices and Services -> Add Integration
- Configure the Smartthings integration the same as for the core integration. 
- See https://www.home-assistant.io/integrations/smartthings for full instructions. 

## __𝐅𝐞𝐚𝐭𝐮𝐫𝐞𝐬__
- Added some missing sensors & controls 
- More capabilities are available than core Smartthings integration
- Only tested with Samsung Fridge Family Hub Model 24K_REF_LCD_FHUB9.0, Samsung Dishwasher Model DA_DW_TP1_21_COMMON and Samsung Wall Oven Model LCD_S905D3_OV_P_US_23K. <b>May not work with other devices.</b>
- Integration may add unwanted sensors/controls for your device. Simply disable the unwanted ones in Home Assistant.
- Integration reports the raw state for sensors from Samsung. Adjust the values using HA templates. e.g Family Hub Power {{(states('sensor.fridge_family_hub_power_meter')) | int /10}}
- Added support for Samsung Bespoke Hood model #NK30CB600W33AA (11/22/25)

Based on: Core Smartthings 2025.3.4
