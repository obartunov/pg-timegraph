"""Finite model for the four fixed paths in experiment.sql. No database reads."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Valid:
    answer: object
    evidence: str

@dataclass(frozen=True)
class Unknown:
    reason: str

@dataclass(frozen=True)
class Malformed:
    violation: str

# One W, one +1 increment, CACHE 1. No resets or concurrent sessions.
def infer(events, generation_owner=None, outer=None):
    if outer not in (None,'COMMIT','ROLLBACK') or generation_owner not in (None,'base','A','B'):
        return Malformed('invalid transaction outcome or generation owner')
    paths={
        'before': 'A_ENTER B_ENTER W_ENTER NEXT INSERT W_LEAVE B_ABORT A_LEAVE',
        'after': 'A_ENTER B_ENTER B_ABORT W_ENTER NEXT INSERT W_LEAVE A_LEAVE',
        'release': 'A_ENTER B_ENTER W_ENTER NEXT INSERT W_LEAVE B_RELEASE A_LEAVE',
        'partial': 'A_ENTER B_ENTER W_ENTER NEXT B_ABORT A_LEAVE'}
    actual=' '.join(e.split()[1] for e in events if e.startswith('OBS ') and len(e.split())>1)
    which=next((k for k,v in paths.items() if v==actual),None)
    if not which:
        return Malformed('expected complete OBS block markers for this fixture')
    expected={'NEXT':'OBS NEXT 42','INSERT':'OBS INSERT 42 {1}',
              'B_ABORT':'OBS B_ABORT '+('P7002' if which=='partial' else 'P7001')}
    if [x for x in events if x.startswith('OBS ')]!=[expected.get(k,'OBS '+k) for k in actual.split()]:
        return Malformed('unexpected payload')
    if which=='after' and generation_owner=='B':
        return Malformed('B already aborted before W')
    if which in ('partial','before'):
        row=Valid(0,'no INSERT' if which=='partial' else 'B aborted')
    elif outer is None:
        row=Unknown('need outer transaction outcome')
    else:
        row=Valid(int(outer=='COMMIT'),'outer transaction outcome')
    # Enumerate feasible choices within this bounded model, not all PostgreSQL.
    owners=['base','A']+([] if which=='after' else ['B'])
    possibilities=set()
    for owner in ([generation_owner] if generation_owner else owners):
        for end in ([outer] if outer else ['COMMIT','ROLLBACK']):
            live=owner=='base' or (end=='COMMIT' and (owner=='A' or which=='release'))
            possibilities.add(43 if live else 42)
    nxt=(Valid(possibilities.pop(),'sequence storage and transaction scope')
         if len(possibilities)==1 else Unknown('surviving storage not determined'))
    return Valid(dict(completed='W_LEAVE' in actual, row=row, next=nxt),
                 'recognized OBS protocol in experiment.sql')
