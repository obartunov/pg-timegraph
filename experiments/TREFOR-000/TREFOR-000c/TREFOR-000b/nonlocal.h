#include <stdio.h>
#include <string.h>
#include <setjmp.h>

typedef struct {
    int act;
    int parent;
    char use;
} Frame;

static Frame frames[64];
static int sp, seq, next_act, pos;
static const char *input;
static jmp_buf escape;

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
static void nest_or_escape(int depth, int abnormal) {
    Frame *f;
    push('I');
    f = &frames[sp-1];
    emit('I',f->act,"hit","42",f->parent);
    if (abnormal && depth==2) longjmp(escape,1);
    if (depth>1) nest_or_escape(depth-1,abnormal);
    pop();
}

static void recover_after_longjmp(void) {
    Frame *f = &frames[sp-1];
    char root[32];
    snprintf(root,sizeof(root),"%d",frames[0].act);
    emit('X',f->act,"abort",root,f->parent);
    sp = 0;
}
