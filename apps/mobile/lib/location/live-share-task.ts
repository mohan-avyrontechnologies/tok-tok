/**
 * The background task that receives fixes while a live share runs.
 *
 * Imported for its side effect — defining the task — and that import has to
 * happen at module scope, before React renders anything. When Android wakes
 * this app to deliver a position it creates the process, loads the JavaScript
 * bundle, and looks for a task with this name. If the file that defines it is
 * only reached through a screen, the task does not exist yet and the fix is
 * dropped.
 *
 * The symptom is the one every background-location feature has first: it
 * works perfectly while the app is open and silently stops the moment it is
 * backgrounded. So this is imported from `app/_layout.tsx`, which is the
 * earliest thing that always runs.
 */
import * as TaskManager from 'expo-task-manager';

import { LIVE_SHARE_TASK, fixesFromTask } from './capture';
import { onFix } from './share-service';

TaskManager.defineTask(LIVE_SHARE_TASK, async ({ data, error }) => {
  if (error) {
    // The platform reporting a problem with the update stream rather than a
    // position. Nothing useful to do from here: the share's own expiry still
    // ends it, and `onFix` is what would have noticed a dead share anyway.
    return;
  }

  // A batch, not a fix. `deferredUpdatesInterval` lets the platform hold
  // several and hand them over together, which is cheaper than waking this
  // process for each one — and is why points carry their own `recorded_at`.
  for (const fix of fixesFromTask(data)) {
    await onFix(fix);
  }
});
