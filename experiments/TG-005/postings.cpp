#include <algorithm>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <numeric>
#include <vector>
#include <string>
using namespace std;
using U=uint32_t;using B=uint8_t;using Clock=chrono::steady_clock;
constexpr U N=1000000,F=4096,V=32;
struct Result {uint64_t n=0,s=0; bool operator==(const Result&o)const{return n==o.n&&s==o.s;}};
struct Pack { vector<U> off;vector<B> payload;bool delta;
 Pack(const vector<vector<U>>& lists,bool d):delta(d){off.push_back(0);for(auto&l:lists){U prev=0;for(U x:l){assert(x>prev);if(d){U z=x-prev;while(z>=128){payload.push_back((z&127)|128);z>>=7;}payload.push_back(z);}else for(int i=0;i<4;i++)payload.push_back((x>>(8*i))&255);prev=x;}off.push_back(payload.size());}}
 template<class Fn>void scan(U k,Fn fn)const{U i=off[k],e=off[k+1],prev=0;while(i<e){U x=0;if(delta){int s=0;B b;do{assert(i<e);b=payload[i++];x|=U(b&127)<<s;s+=7;}while(b&128);prev+=x;x=prev;}else{assert(i+4<=e);for(int j=0;j<4;j++)x|=U(payload[i++])<<(8*j);}fn(x);}assert(i==e);}
 size_t bytes()const{return off.size()*4+payload.size();}
 void save(string name)const{ofstream f(name,ios::binary);f.write((char*)off.data(),off.size()*4);f.write((char*)payload.data(),payload.size());assert(f.good());}
};
int main(){ifstream in("results/members.tsv");assert(in.good());vector<vector<U>> compound(F*V),global(F);vector<B> version(N+1,255);U v,f,t;uint64_t rows=0;while(in>>v>>f>>t){assert(v>=101&&v<=132&&f>=1&&f<=F&&t>=1&&t<=N);v-=101;--f;assert(version[t]==255||version[t]==v);version[t]=v;compound[f*V+v].push_back(t);global[f].push_back(t);rows++;}assert(rows==2999250);for(U t=1;t<=N;t++)assert(version[t]<V);for(auto&l:global){sort(l.begin(),l.end());assert(adjacent_find(l.begin(),l.end())==l.end());}for(auto&l:compound)assert(is_sorted(l.begin(),l.end())&&adjacent_find(l.begin(),l.end())==l.end());
 auto construct=[&](string name,const vector<vector<U>>&lists,bool delta){auto a=Clock::now();Pack p(lists,delta);auto b=Clock::now();for(U k=0;k<lists.size();k++){vector<U> r;p.scan(k,[&](U x){r.push_back(x);});assert(r==lists[k]);}cout<<"SIZE\t"<<name<<"\t"<<p.bytes()<<"\t"<<chrono::duration<double,milli>(b-a).count()<<"\n";p.save("results/"+name+".bin");return p;};
 Pack gf=construct("global-fixed",global,false),gd=construct("global-delta",global,true),cf=construct("compound-fixed",compound,false),cd=construct("compound-delta",compound,true);ofstream vf("results/version.bin",ios::binary);vf.write((char*)version.data(),version.size());vf.close();cout<<"VERSION_BYTES\t"<<version.size()<<"\n";
 vector<vector<uint64_t>> vb(V,vector<uint64_t>((N+64)/64));for(U t=1;t<=N;t++)vb[version[t]][t/64]|=1ull<<(t%64);cout<<"VERSION_BITMAP_BYTES\t"<<V*vb[0].size()*8<<"\n";
 // Exact set verification of every posting and compound list, not just probes.
 for(U f=0;f<F;f++){vector<vector<U>> reconstructed(V);gd.scan(f,[&](U t){reconstructed[version[t]].push_back(t);});for(U v=0;v<V;v++)assert(reconstructed[v]==compound[f*V+v]);}
 auto expected=[&](U f,U v,bool scoped){Result r;for(U t:global[f])if(!scoped||version[t]==v){r.n++;r.s+=t;}return r;};
 auto query=[&](int method,U f,U v,bool scoped){Result r;auto add=[&](U t){r.n++;r.s+=t;};if(method==0||method==1||method==4){auto &p=method==0?gf:gd;p.scan(f,[&](U t){if(!scoped||(method==4?bool(vb[v][t/64]&(1ull<<(t%64))):version[t]==v))add(t);});}else{auto&p=method==2?cf:cd;if(scoped)p.scan(f*V+v,add);else for(U k=0;k<V;k++)p.scan(f*V+k,add);}return r;};
 const char* names[]={"global-fixed","global-delta","compound-fixed","compound-delta","global-delta-version-bitmap"};ofstream log("results/native_timings.tsv");log<<"method\tscope\tprobe\tmatched\tidsum\tns\n";uint64_t sink=0;for(int m=0;m<5;m++)for(bool scoped:{true,false}){vector<double> tm;for(int rep=0;rep<101;rep++)for(U i=1;i<=100;i++){U f=i*71%F,v=i*7%V;auto a=Clock::now();auto r=query(m,f,v,scoped);auto b=Clock::now();assert(r==expected(f,v,scoped));sink+=r.s;if(rep){auto ns=chrono::duration<double,nano>(b-a).count();tm.push_back(ns);log<<names[m]<<'\t'<<(scoped?"version":"all")<<'\t'<<i<<'\t'<<r.n<<'\t'<<r.s<<'\t'<<ns<<'\n';}}sort(tm.begin(),tm.end());cout<<"TIME\t"<<names[m]<<'\t'<<(scoped?"version":"all")<<'\t'<<tm[tm.size()/2]<<'\t'<<tm[tm.size()*95/100]<<"\n";}cout<<"ALL POSTINGS ORACLES PASS\t"<<sink<<"\n";}
