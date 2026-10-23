/**
 * Asking which place somebody meant, once.
 *
 * A task can carry the words a place was named by — "Manikonda" — without
 * carrying a coordinate, and until now that task could never fire anywhere:
 * nothing turned a name into a point, and a fence needs one.
 *
 * Two calls, and the first one usually answers without asking anything. If
 * this person has already said which Manikonda they meant, the server returns
 * the place and the card never appears. That is what makes a single
 * confirmation acceptable rather than a question every time.
 *
 * No arithmetic and no phrasing here. The server picks the candidates, filters
 * the ones too broad to put a fence around, and supplies the wording for a
 * place trigger — because that wording is an accuracy promise and Android's
 * geofencing is not punctual enough to keep a stronger one.
 */
import { useCallback, useState } from 'react';

import type { components } from '@toktok/api-client';

import { api, errorMessage, UNREACHABLE } from './api';
import type { Place } from './places';

export type Candidate = components['schemas']['CandidateOut'];

export interface Asked {
  /** Already answered, so nothing is asked. */
  place: Place | null;
  candidates: Candidate[];
  /**
   * The geocoder could not be reached. Different from an empty candidate
   * list, which means there is no such place — one is worth retrying and the
   * other is not, and a card that said "no such place" for a network failure
   * would be lying.
   */
  unavailable: string | null;
  /** How a place trigger is described, decided by the server. */
  wording: string;
}

export function useNamedPlace() {
  const [asked, setAsked] = useState<Asked | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  /**
   * What this person means by this name.
   *
   * `near` is a bias and not a filter: the Manikonda down the road should
   * come first and the one four hundred kilometres away should still be
   * offered, because they might mean it.
   */
  const ask = useCallback(
    async (said: string, near?: { latitude: number; longitude: number }): Promise<Asked | null> => {
      setBusy(true);
      setError(null);
      try {
        const { data, error: failed } = await api.POST('/v1/places/resolve', {
          body: { said, latitude: near?.latitude ?? null, longitude: near?.longitude ?? null },
        });
        if (failed || !data) {
          setError(errorMessage(failed, 'That place could not be looked up.'));
          return null;
        }
        const answer: Asked = {
          place: (data.place as Place | null) ?? null,
          candidates: data.candidates ?? [],
          unavailable: data.unavailable ?? null,
          wording: data.wording,
        };
        setAsked(answer);
        return answer;
      } catch {
        setError(UNREACHABLE);
        return null;
      } finally {
        setBusy(false);
      }
    },
    [],
  );

  /**
   * Record which one they picked, for ever.
   *
   * The whole candidate goes back rather than an index into the list, because
   * that list came from a shared cache that may have been refreshed between
   * the question and the answer — an index would then point somewhere else.
   */
  const choose = useCallback(async (said: string, candidate: Candidate): Promise<Place | null> => {
    setBusy(true);
    setError(null);
    try {
      const { data, error: failed } = await api.POST('/v1/places/mentioned', {
        body: {
          said,
          label: candidate.label,
          latitude: candidate.latitude,
          longitude: candidate.longitude,
        },
      });
      if (failed || !data) {
        setError(errorMessage(failed, 'That place could not be saved.'));
        return null;
      }
      return data as Place;
    } catch {
      setError(UNREACHABLE);
      return null;
    } finally {
      setBusy(false);
    }
  }, []);

  return { asked, busy, error, ask, choose };
}
