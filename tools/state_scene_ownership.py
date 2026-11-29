"""Reviewed ownership rules for two specific fighter SceneNode arrays.

Never infer a union member from its numeric value or renderType. Rules follow
the pinned source's writers and object ownership, including retained pointers.
All other SceneNode owners and union members remain uninterpreted.
"""
from dataclasses import replace

CLONES = 'decomp/src/fighter_skeleton.c::gSkeletonCloneParts'
FIGHTERS = 'decomp/src/fighter_pose.c::gFighterSkeletons'


def describe(symbol):
    slots = {CLONES: 3, FIGHTERS: 2}.get(symbol.identity)
    if slots is None:
        return symbol, {}
    if symbol.size != slots * 20 * 132:
        return symbol, {}
    sites = {site['path']: site for site in symbol.unions}
    if len(sites) != len(symbol.unions):
        return symbol, {}
    selected, pointers = {}, []
    for slot in range(slots):
        for node in range(20):
            base = (slot * 20 + node) * 132
            members = [('clothWorkOrFade', 124, 'clothWork')]
            if symbol.identity == CLONES:
                members.append(('param', 116, 'cloneSource'))
            elif node == 1:
                members.append(('param', 116, 'skinMatrices'))
            for field, offset, member in members:
                path = '[%d][%d].%s' % (slot, node, field)
                site = sites.get(path)
                if site is None or site['offset'] != base + offset or site['size'] != 4:
                    return symbol, {}
                branches = [a for a in site['alternatives'] if a['name'] == member]
                if len(branches) != 1:
                    return symbol, {}
                branch = branches[0]
                if (not branch['complete'] or branch['size'] != 4
                        or tuple(map(tuple, branch['pointers'])) != ((0, 4, 'data'),)):
                    return symbol, {}
                pointers.append((site['offset'], 4, 'data'))
                selected[path] = {'member': member, 'offset': site['offset'],
                                  'rule': 'fighter-scene-ownership-v1'}
    previous = {slot: (width, kind) for slot, width, kind in symbol.pointers}
    for slot, width, kind in pointers:
        if slot in previous and previous[slot] != (width, kind):
            return symbol, {}
        previous[slot] = (width, kind)
    # Do not mark the entire object typed: other unions/padding remain unaudited.
    return replace(symbol, pointers=tuple((slot, *value) for slot, value in sorted(previous.items()))), selected
