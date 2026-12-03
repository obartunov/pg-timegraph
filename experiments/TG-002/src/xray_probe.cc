#include <xray/xray_interface.h>
#include <cstdio>
#include <csetjmp>
#include <ctime>
#include <dlfcn.h>
#include <cstdint>
#define NEVER __attribute__((xray_never_instrument))
#define TRACE __attribute__((xray_always_instrument,noinline))
struct Event {int32_t id;XRayEntryType type;uint64_t ns;};
static Event buf[128];static unsigned n=0;
static std::jmp_buf jump_env;
NEVER static void handler(int32_t id, XRayEntryType type) {if(n<128){timespec t{};clock_gettime(CLOCK_MONOTONIC,&t);buf[n++]={id,type,(uint64_t)t.tv_sec*1000000000+t.tv_nsec};}}
extern "C" TRACE int inner(int n) {return n+1;}
extern "C" TRACE int outer(int n) {volatile int v=inner(n);return v*2;}
extern "C" TRACE void escape_frame() {std::longjmp(jump_env,1);}
NEVER int main() {
    if(!__xray_set_handler(handler) || __xray_patch()!=SUCCESS) return 2;
    volatile int v=outer(4);
    if(setjmp(jump_env)==0) escape_frame();
    if(__xray_unpatch()!=SUCCESS) return 3;
    for(unsigned i=0;i<n;i++) {Dl_info info{};auto addr=__xray_function_address(buf[i].id);dladdr((void*)addr,&info);std::printf("%u %d %d %llu %s\n",i+1,buf[i].id,buf[i].type,(unsigned long long)buf[i].ns,info.dli_sname?info.dli_sname:"unknown");}
    std::printf("result %d\n",(int)v);return v==10?0:4;
}
