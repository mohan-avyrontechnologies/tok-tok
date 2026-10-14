/**
 * Why an alarm stopped ringing.
 *
 * The strings are what the Kotlin writes down — see `Outcome` in
 * `AlarmRingerService.kt`, which is the only place they are produced. They
 * are deliberately five and not two, because "it stopped" is not one event:
 * completing a reminder, putting it off, silencing it and nobody being there
 * all lead somewhere different, and collapsing them would mean ticking off
 * reminders that nobody dealt with.
 */
export type AlarmOutcome =
  /** Done was pressed. The reminder should be completed. */
  | 'done'
  /**
   * Snooze was pressed.
   *
   * Already re-armed natively by the time this is read, so the phone will
   * ring again with no help from here. What is still outstanding is telling
   * the server, so the other devices agree.
   */
  | 'snooze'
  /**
   * Silenced without being dealt with — the power button, or a newer alarm
   * arriving on top of this one.
   *
   * Explicitly *not* "done". Pressing power to stop a noise is not a
   * statement about the task, and recording it as one would quietly complete
   * the reminder somebody was least awake for.
   */
  | 'dismissed'
  /** The app asked it to stop, because it is handling it on screen. */
  | 'stopped'
  /** It rang the full cap out with nobody there. */
  | 'expired';

/** Where an alarm is in its life, as reported while the app is running. */
export type AlarmState = 'ringing' | AlarmOutcome;

export interface AlarmStateEvent {
  reminderId: string;
  state: AlarmState;
}

/** Something somebody pressed while no JavaScript was running. */
export interface PendingAlarmAction {
  reminderId: string;
  outcome: AlarmOutcome;
  /** When it was pressed, which may be hours before this is read. */
  atMs: number;
}

/** An alarm currently armed in `AlarmManager`. */
export interface ScheduledAlarm {
  reminderId: string;
  title: string;
  body: string;
  atMs: number;
  /** How long it will ring before giving up, in milliseconds. */
  maxRingMs: number;
}
