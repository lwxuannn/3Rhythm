"""
3Rhythm shared application services.

The laptop host (echobin_host.py, real ESP32), the 3Rhythm Simulator (sim_demo/sim_server.py)
and the dashboard all use these modules, so a bin reading or a dropped item goes through the
same code whether it came from hardware or from the simulator:

    config     every threshold and timeout, in one place (environment variables override)
    store      the SQLite database: connection settings, schema, safe migrations, backups
    services   record a detection, a bin reading, a sort confirmation, a review, a heartbeat
    alerts     bin-full alert lifecycle (new, acknowledged, emptying, resolved) and the
               notification outbox that the Telegram bot delivers from
    health     Online / Stale / Offline / Unknown / Error for every component
    metrics    verified accuracy, precision, recall, F1 and the confusion matrix
    reports    daily and weekly summaries from stored data only

Standard library only, so the laptop host needs nothing new installed.
The package keeps the old "echobin" name on purpose, like echobin_host.py and echobin.db.
"""
