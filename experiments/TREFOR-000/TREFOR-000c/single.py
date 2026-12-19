from pathlib import Path

def single_lines(sql):
    # This fixture has two PL/pgSQL functions bounded by $$ and no line comments.
    commands=[]
    inside=False
    for line in sql.splitlines():
        if inside:
            commands[-1]+=' '+line.strip()
        else:
            commands.append(line)
        if line.count('$$')%2: inside=not inside
    assert not inside
    return '\n'.join(commands)+'\n'
if __name__=='__main__':print(single_lines(Path('experiment.sql').read_text()))
