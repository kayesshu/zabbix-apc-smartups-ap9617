# APC Smart-UPS 3000 XL with AP9617 for Zabbix 7.4

[Download the importable YAML](template_apc_smartups_3000xl_ap9617.yaml) · [Check the voltage readings](#check-the-voltage-readings) · [AP9617 firmware](#ap9617-firmware) · [Validation](#validation)

Monitor a single-phase Smart-UPS XL through the first-generation APC network management card (AP9617, SUMX). The template uses read-only SNMP GETs with numeric OIDs. No MIB installation, external script, phase discovery or firmware change is required to try it.

| Included | What you can see |
| --- | --- |
| 33 enabled items | Input and output voltage and frequency, load, current, mode, battery health, runtime, internal temperature, transfer limits, last transfer cause, self-test and inventory |
| 2 optional items | External battery pack count and faulty pack count, if reported by the UPS |
| 19 triggers | Power, battery, self-test, load, temperature, communication and missing data alerts |
| 1 dashboard and 6 graphs | Current mode, readings and trends for voltage, frequency, battery charge, load, runtime and temperature |

The template was tested on **Zabbix 7.4.14** with simulated SNMPv1 responses. Confirm the readings on the physical card before relying on alerts.

## Install

1. Open **Data collection → Templates → Import** and select [template_apc_smartups_3000xl_ap9617.yaml](template_apc_smartups_3000xl_ap9617.yaml). Review the preview and import into **Templates/Power**.
2. On the UPS host, add or check the **SNMP** interface for the card on UDP port 161. Use a read-only account or community. For a legacy installation using SNMPv1, select **SNMPv1**. Store the community in a secret host macro such as `{$APC.SNMP.COMMUNITY}` and reference it in the interface's community field. Keep a working secure SNMP configuration if already supported.
3. Link **APC Smart-UPS 3000 XL AP9617 by SNMP** and save. During migration, use a test host or temporarily disable the old phase triggers on this host. The new template has separate `apc.*` keys. It does not change existing alerts.
4. In **Monitoring → Latest data**, compare **Input voltage**, **Output voltage**, **UPS output mode**, **Battery charge**, **Estimated runtime remaining** and **Output load** with the UPS display or card interface. Use **Execute now** for infrequent inventory items. The host dashboard is named **APC Smart-UPS XL**.
5. Review the [alarm limits](#alarm-limits) and any unsupported items. Enable the two external pack counters only after confirming that the card reports meaningful values. An XL model can support external batteries without reporting pack health.
6. Retire the previous APC template when the new data is trustworthy. **Unlink** keeps inherited items and triggers, so disable the old checks if retaining history. **Unlink and clear** removes the inherited configuration and can remove its history. Export anything you need first.

**Network safety.** SNMPv1 sends the community in clear text. Restrict access to the Zabbix server or proxy on a protected management network. Keep the card off the public internet. The template contains no community string or write operations. The card description and UPS inventory collected inside Zabbix can contain device identifiers.

## Check the voltage readings

The built-in [APC UPS by SNMP template](https://github.com/zabbix/zabbix/blob/release/7.4/templates/power/apc/apc_ups_snmp/template_power_apc_ups_snmp.yaml) uses default phase limits of 197–243 V. The APC phase objects can return `-1` for unsupported measurements. A stream of `-1` values satisfies a simple “below 197 V” comparison. Actual readings above 243 V also trigger the old rule. An event title alone cannot distinguish the two cases.

Compare the latest old phase values and the new scalars at the same time. This template uses the following whole-volt readings from [PowerNet-MIB](https://github.com/librenms/librenms/blob/master/mibs/apc/PowerNet-MIB).

| Reading | Numeric OID | Interpretation |
| --- | --- | --- |
| Input, `upsAdvInputLineVoltage` | `1.3.6.1.4.1.318.1.1.1.3.2.1.0` | AC volts |
| Output, `upsAdvOutputVoltage` | `1.3.6.1.4.1.318.1.1.1.4.2.1.0` | AC volts |
| Mode, `upsBasicOutputStatus` | `1.3.6.1.4.1.318.1.1.1.4.1.1.0` | 2 online, 3 on battery, 4 boost, 12 trim |
| Runtime, `upsAdvBatteryRunTimeRemaining` | `1.3.6.1.4.1.318.1.1.1.2.2.3.0` | Hundredths of a second, converted to seconds |
| XL external packs, total and faulty | `1.3.6.1.4.1.318.1.1.1.2.2.5.0` and `1.3.6.1.4.1.318.1.1.1.2.2.6.0` | Counts, optional |

For a direct comparison from the polling network, use the following optional Net-SNMP check. It assumes an existing read-only SNMPv1 community in a protected Net-SNMP configuration file. Set `UPS_HOST` to the address of the AP9617. Each request reads one object so an unsupported phase OID cannot invalidate the other results.

```sh
: "${UPS_HOST:?Set UPS_HOST to the card address}"
base=1.3.6.1.4.1.318.1.1.1
for suffix in 3.2.1.0 4.2.1.0 9.2.3.1.3.1.1.1 9.3.3.1.3.1.1.1 2.2.5.0 2.2.6.0
do
    snmpget -v1 -On -t 3 -r 0 "$UPS_HOST" ".$base.$suffix"
done
```

The first pair is scalar input/output, the second is old phase 1 input/output, and the third is optional pack data. If the scalars show about 230 V while the phase values are `-1` or `noSuchName`, use the scalars. If the scalars also read out of range, check the UPS display, operating mode and utility conditions before changing any limits. If all requests time out, check the host interface, source IP access list and SNMP version.

## Alarm limits

Override these template macros on the host as needed. The 230 V defaults are monitoring choices. Changing them does not alter the UPS transfer points, which appear separately under the `config` component.

| Host macros | Default | Alarm condition |
| --- | --- | --- |
| `{$APC.INPUT.MIN}`, `{$APC.INPUT.MAX}` | 207, 253 V | All positive input readings below or all above the limits, outside battery mode |
| `{$APC.OUTPUT.MIN}`, `{$APC.OUTPUT.MAX}` | 207, 253 V | All positive output readings below or all above the limits |
| `{$APC.RUNTIME.MIN}` | 600 s | At or below the threshold on battery. Allow time for orderly shutdown |
| `{$APC.LOAD.MAX}` | 85% | Five high samples within six minutes. Above 100% also raises an immediate overload alarm |
| `{$APC.TEMP.MAX}` | 40 °C | Five high internal temperature samples within six minutes |

Voltage is polled once a minute. A range alert requires at least 15 readings in the last 15 minutes, all positive and on the same side of the limits. A normal reading clears it. Two consecutive zero readings have a separate alert. Input zero is expected on battery, and output zero is expected when the UPS reports off. Battery mode itself requires two consecutive 30-second samples. The runtime alarm can fire immediately.

Negative voltages and values above 400 V are discarded. The template also rejects 255 °C and the missing-runtime value 4294967295. Five minutes without valid voltage data raises a data alert while the card is responding. A missing agent uptime raises a separate SNMP alert. A reported loss of communication between the card and UPS is tracked independently.

## AP9617 firmware

Schneider Electric lists [APC_SUMX_393_EN for AP9617, AP9618 and AP9619 in Smart-UPS units](https://www.se.com/us/en/download/document/APC_SUMX_393_EN/). The listed release date is 18 May 2021. The file `apc_hw02_aos394_sumx393.exe` contains **AOS 3.9.4** and **SUMX 3.9.3**, newer than AOS 2.6.4 and SUMX 2.6.1. This updates the network card. The UPS controller has separate firmware.

The listing identifies the target package but does not confirm a direct upgrade from every 2.x revision. Before flashing, confirm the supported sequence for the installed revision with Schneider, save the configuration, plan for interrupted monitoring and arrange local recovery access. Use only the matching NMC1/HW02 Smart-UPS package. Firmware binaries are excluded from this repository.

## Validation

The YAML was imported, linked to a test host and re-exported on Zabbix 7.4.14. A simulated SNMPv1 agent supplied all 33 enabled objects. Extra polls accelerated the voltage tests.

| Simulated input | Observed behavior |
| --- | --- |
| 207 V input and 253 V output | No range alarm |
| 206 V input and 254 V output | Both range alarms opened after 15 samples and cleared on return to 230/231 V |
| Voltage `-1`, temperature `255`, runtime `4294967295` | Invalid values discarded, previous good samples retained |
| On battery, input 0 V, runtime 48,000 ticks | Battery and 480-second runtime alerts opened, no input range alarm |
| Online with repeated 0 V output | Separate zero-output alert opened |
| Battery fault, replacement flag, failed self-test and 111% load | All four alerts opened and cleared after recovery |

Run `python3 tests/check_template.py` with Python 3 and PyYAML for offline reference, dashboard layout and conversion checks. Supply an optional path to a local PowerNet-MIB file to verify all 33 APC OIDs. The other two OIDs are standard SNMP system objects.
