/* Minimal libclang C API declarations, stable layout used by clang 17.
 * Read-only compiler-based structural index. Not a dataflow analyzer.
 * stdout TSV: F definitions, C call expressions, M macro expansions,
 * B referenced functions in selected methods-table initializers. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <ctype.h>

typedef void *CXIndex;
typedef void *CXTranslationUnit;
typedef void *CXFile;
typedef void *CXDiagnostic;
typedef struct { const void *data; unsigned private_flags; } CXString;
typedef struct { int kind; int xdata; const void *data[3]; } CXCursor;
typedef struct { int kind; void *data[2]; } CXType;
typedef struct { const void *ptr_data[2]; unsigned int_data; } CXSourceLocation;
typedef struct { const void *ptr_data[2]; unsigned begin_int_data, end_int_data; } CXSourceRange;
typedef unsigned (*CXCursorVisitor)(CXCursor, CXCursor, void *);
extern CXIndex clang_createIndex(int,int);
extern void clang_disposeIndex(CXIndex);
extern int clang_parseTranslationUnit2(CXIndex,const char *,const char *const*,int,void*,unsigned,unsigned,CXTranslationUnit*);
extern void clang_disposeTranslationUnit(CXTranslationUnit);
extern CXCursor clang_getTranslationUnitCursor(CXTranslationUnit);
extern unsigned clang_visitChildren(CXCursor,CXCursorVisitor,void*);
extern unsigned clang_isCursorDefinition(CXCursor);
extern CXString clang_getCursorSpelling(CXCursor);
extern CXString clang_getCursorUSR(CXCursor);
extern CXString clang_getTypeSpelling(CXType);
extern CXString clang_getCursorKindSpelling(int);
extern CXCursor clang_getCursorReferenced(CXCursor);
extern CXCursor clang_getCursorSemanticParent(CXCursor);
extern CXType clang_getCursorType(CXCursor);
extern CXSourceLocation clang_getCursorLocation(CXCursor);
extern CXSourceRange clang_getCursorExtent(CXCursor);
extern CXSourceLocation clang_getRangeEnd(CXSourceRange);
extern void clang_getExpansionLocation(CXSourceLocation,CXFile*,unsigned*,unsigned*,unsigned*);
extern void clang_getSpellingLocation(CXSourceLocation,CXFile*,unsigned*,unsigned*,unsigned*);
extern CXString clang_getFileName(CXFile);
extern const char *clang_getCString(CXString);
extern void clang_disposeString(CXString);
extern unsigned clang_Location_isInSystemHeader(CXSourceLocation);
extern unsigned clang_getNumDiagnostics(CXTranslationUnit);
extern CXDiagnostic clang_getDiagnostic(CXTranslationUnit,unsigned);
extern unsigned clang_getDiagnosticSeverity(CXDiagnostic);
extern CXString clang_formatDiagnostic(CXDiagnostic,unsigned);
extern void clang_disposeDiagnostic(CXDiagnostic);
extern unsigned clang_defaultDiagnosticDisplayOptions(void);
extern CXString clang_getClangVersion(void);

/* CXCursorKind and visit results from the public C API. */
enum { FieldDecl=6, FunctionDecl=8, VarDecl=9, ParmDecl=10,
       DeclRefExpr=101, MemberRefExpr=102, CallExpr=103, MacroExpansion=502,
       ChildContinue=1, ChildRecurse=2 };
static const char *root;
static size_t rootlen;
static char fn[768], fnusr[1024], table[768], tabletype[768];
static unsigned count_calls;
static void cxcopy(char *dst,size_t n,CXString s) {
 const char *p=clang_getCString(s); snprintf(dst,n,"%s",p?p:""); clang_disposeString(s);
 for(char *q=dst;*q;q++) if(*q=='\n'||*q=='\r'||*q=='\t') *q=' ';
}
static int loc(CXSourceLocation l,char *path,size_t n,unsigned *line,unsigned *col,int spelling) {
 CXFile f=0; unsigned off=0;
 if(spelling) clang_getSpellingLocation(l,&f,line,col,&off); else clang_getExpansionLocation(l,&f,line,col,&off);
 if(!f) {path[0]=0;return 0;}
 char raw[4096]; cxcopy(raw,sizeof raw,clang_getFileName(f));
 if(strncmp(raw,root,rootlen)||raw[rootlen]!='/') {path[0]=0;return 0;}
 snprintf(path,n,"%s",raw+rootlen+1); return 1;
}
static int macro_interest(const char *n) {
 return strstr(n,"EXPANDED")||strstr(n,"ExpandedObject")||strstr(n,"EOHP")||!strncmp(n,"EOH_",4)||!strncmp(n,"AARR_",5)||!strncmp(n,"ER_FLAG_",8)||!strncmp(n,"PG_DETOAST_DATUM",15)||!strncmp(n,"PG_GETARG_",10)||!strncmp(n,"DatumGet",8)||!strncmp(n,"VARTAG_",7)||!strncmp(n,"VARATT_IS_",10)||!strncmp(n,"ExecMaterialize",15)||!strncmp(n,"TTS_",4)||!strcmp(n,"FunctionCallInvoke")||!strcmp(n,"slot_getattr")||!strcmp(n,"slot_getallattrs");
}
static unsigned walk(CXCursor c,CXCursor parent,void *arg) {
 (void)parent;(void)arg;
 char p[4096],name[768],usr[1024],type[768],rp[4096],rname[768],ru[1024],kind[128],owner[768],sp[4096];
 unsigned l=0,col=0,rl=0,rc=0,el=0,ec=0,sl=0,sc=0;
 if(c.kind==FunctionDecl) {
  if(!clang_isCursorDefinition(c)||!loc(clang_getCursorLocation(c),p,sizeof p,&l,&col,0)) return ChildContinue;
  cxcopy(fn,sizeof fn,clang_getCursorSpelling(c));cxcopy(fnusr,sizeof fnusr,clang_getCursorUSR(c));
  cxcopy(type,sizeof type,clang_getTypeSpelling(clang_getCursorType(c)));
  loc(clang_getRangeEnd(clang_getCursorExtent(c)),rp,sizeof rp,&el,&ec,0);
  printf("F\t%s\t%u\t%u\t%u\t%s\t%s\t%s\n",p,l,col,el,fn,fnusr,type);
  clang_visitChildren(c,walk,NULL);fn[0]=fnusr[0]=0;return ChildContinue;
 }
 if(c.kind==MacroExpansion) {
  cxcopy(name,sizeof name,clang_getCursorSpelling(c));
  if(macro_interest(name)&&loc(clang_getCursorLocation(c),p,sizeof p,&l,&col,0)) printf("M\t%s\t%u\t%u\t%s\n",p,l,col,name);
  return ChildContinue;
 }
 if(c.kind==VarDecl&&!fn[0]&&!table[0]) {
  cxcopy(type,sizeof type,clang_getTypeSpelling(clang_getCursorType(c)));
  if(strstr(type,"ExpandedObjectMethods")||strstr(type,"TupleTableSlotOps")||strstr(type,"TableAmRoutine")) {
   cxcopy(table,sizeof table,clang_getCursorSpelling(c));snprintf(tabletype,sizeof tabletype,"%s",type);
   clang_visitChildren(c,walk,NULL);table[0]=tabletype[0]=0;return ChildContinue;
  }
  return ChildContinue;
 }
 if(c.kind==DeclRefExpr&&table[0]) {
  CXCursor ref=clang_getCursorReferenced(c);
  if(ref.kind==FunctionDecl&&loc(clang_getCursorLocation(c),p,sizeof p,&l,&col,0)) {
   cxcopy(name,sizeof name,clang_getCursorSpelling(ref));cxcopy(usr,sizeof usr,clang_getCursorUSR(ref));
   printf("B\t%s\t%u\t%u\t%s\t%s\t%s\t%s\n",p,l,col,table,tabletype,name,usr);
  }
 }
 if(c.kind==CallExpr&&fn[0]&&loc(clang_getCursorLocation(c),p,sizeof p,&l,&col,0)) {
  CXCursor ref=clang_getCursorReferenced(c);CXCursor own=clang_getCursorSemanticParent(ref);
  cxcopy(rname,sizeof rname,clang_getCursorSpelling(ref));cxcopy(ru,sizeof ru,clang_getCursorUSR(ref));
  cxcopy(owner,sizeof owner,clang_getCursorSpelling(own));cxcopy(type,sizeof type,clang_getTypeSpelling(clang_getCursorType(ref)));
  cxcopy(kind,sizeof kind,clang_getCursorKindSpelling(ref.kind));
  loc(clang_getCursorLocation(ref),rp,sizeof rp,&rl,&rc,0);
  loc(clang_getCursorLocation(c),sp,sizeof sp,&sl,&sc,1);
  printf("C\t%s\t%u\t%u\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%u\t%s\t%s\t%u\t%u\n",p,l,col,fn,fnusr,kind,rname,ru,owner,rp,rl,type,sp,sl,sc);count_calls++;
 }
 /* Only recurse through project definitions/initializers. */
 if(fn[0]||table[0])return ChildRecurse;
 return ChildContinue;
}
int main(int argc,char **argv){
 if(argc<3){fprintf(stderr,"usage: index-calls ROOT FILE [CLANG FLAGS...]\n");return 2;}
 root=argv[1];rootlen=strlen(root);CXIndex index=clang_createIndex(0,0);CXTranslationUnit tu=0;
 int rc=clang_parseTranslationUnit2(index,argv[2],(const char *const*)(argv+3),argc-3,NULL,0,1,&tu);
 if(rc||!tu){fprintf(stderr,"parse error %d\n",rc);clang_disposeIndex(index);return 3;}
 unsigned errors=0,n=clang_getNumDiagnostics(tu);
 for(unsigned i=0;i<n;i++){CXDiagnostic d=clang_getDiagnostic(tu,i);unsigned sev=clang_getDiagnosticSeverity(d);if(sev>=3){char msg[4096];cxcopy(msg,sizeof msg,clang_formatDiagnostic(d,clang_defaultDiagnosticDisplayOptions()));fprintf(stderr,"%s\n",msg);errors++;}clang_disposeDiagnostic(d);}
 if(!errors)clang_visitChildren(clang_getTranslationUnitCursor(tu),walk,NULL);
 clang_disposeTranslationUnit(tu);clang_disposeIndex(index);
 return errors?4:0;
}
