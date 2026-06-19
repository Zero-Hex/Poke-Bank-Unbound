// Shared Pokémon filter helpers, so Bank and Vault can't drift apart.

import type { Pokemon } from '../types/pokemon'

export interface EvoTarget { target_id: number }

/**
 * Free-text search across a Pokémon's fields plus a few keywords ("shiny",
 * "evolve"/"can evolve", and — when `duplicateSpecies` is supplied —
 * "duplicate", i.e. a species you own more than one of, like two Pidgeys).
 * `searchLower` must already be lower-cased and trimmed; empty matches all.
 */
export function matchesSearch(
  m: Pokemon,
  searchLower: string,
  evoSet: Set<number>,
  duplicateSpecies?: Set<number>,
): boolean {
  if (!searchLower) return true
  return (
    m.name.toLowerCase().includes(searchLower) ||
    (m.nick ? m.nick.toLowerCase().includes(searchLower) : false) ||
    m.nature.toLowerCase().includes(searchLower) ||
    m.ability.toLowerCase().includes(searchLower) ||
    (m.item ? m.item.toLowerCase().includes(searchLower) : false) ||
    (m.types?.some(t => t.toLowerCase().includes(searchLower)) ?? false) ||
    m.moves.some(mv => mv.toLowerCase().includes(searchLower)) ||
    (m.shiny && 'shiny'.includes(searchLower)) ||
    (m.gender ? m.gender.toLowerCase().includes(searchLower) : false) ||
    (evoSet.has(m.species) && ('evolve'.includes(searchLower) || 'can evolve'.includes(searchLower))) ||
    (!!duplicateSpecies && duplicateSpecies.has(m.species) && 'duplicate'.includes(searchLower))
  )
}

/**
 * "Missing evolution" filter: the Pokémon can evolve AND you haven't already
 * caught any of its evolution targets.
 *
 * `evoFull[species]` lists targets by internal species id, while `dexCaught`
 * holds national dex numbers — so translate via `speciesNational` before
 * comparing. (Bank had this right; Vault used a `level >= 50` guess.)
 */
export function matchesMissingEvo(
  species: number,
  evoSet: Set<number>,
  evoFull: Record<string, EvoTarget[]>,
  speciesNational: Record<string, number>,
  dexCaught: Set<number>,
): boolean {
  if (!evoSet.has(species)) return false
  const targets = evoFull[String(species)] ?? []
  const alreadyHaveEvo = targets.some(e => {
    const national = speciesNational[String(e.target_id)] ?? e.target_id
    return dexCaught.has(national)
  })
  return !alreadyHaveEvo
}
