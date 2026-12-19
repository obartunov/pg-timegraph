#include <stdio.h>
#include <string.h>

typedef struct {
    int act;
    int parent;
    char use;
} Frame;

static Frame frames[64];
static int sp, seq, next_act;

static void runtime_init(void) {
    sp = seq = next_act = 0;
}

static void emit(char use, int act, const char *kind, const char *value,
                 int parent) {
    char path[256] = "";
    int i;
    for (i=0; i<sp; ++i) {
        if (i) strcat(path,"/");
        strcat(path,(char[]){frames[i].use,'\0'});
    }
    printf("r1 %d %c %d %s %s %d %c %s\n",
           ++seq,use,act,kind,value,parent,
           sp ? frames[0].use : '-',path);
}

static void push(char use) {
    Frame *f = &frames[sp++];
    f->act = ++next_act;
    f->parent = sp>1 ? frames[sp-2].act : 0;
    f->use = use;
    emit(use,f->act,"enter","-",f->parent);
}

static void pop(void) {
    Frame *f = &frames[sp-1];
    emit(f->use,f->act,"leave","-",f->parent);
    --sp;
}

static void enter_root(char use) {
    push(use);
}

static void leave_root(void) {
    pop();
}

#if defined(__GNUC__) && !defined(__clang__)
__attribute__((noinline,noclone))
#else
__attribute__((noinline))
#endif
static void nest(int depth) {
    Frame *f;
    push('I');
    f = &frames[sp-1];
    emit('I',f->act,"hit","42",f->parent);
    if (depth>1) nest(depth-1);
    pop();
}
