#include <juce_audio_processors/juce_audio_processors.h>
#include <juce_events/juce_events.h>
#include <cstdio>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <vector>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

struct Header { char magic[4]; uint32_t frames; uint32_t channels; };
static_assert(sizeof(Header)==12);
static bool readExact(void* data, size_t size) {
    auto* p = static_cast<unsigned char*>(data);
    while(size) { auto n=std::fread(p,1,size,stdin); if(!n) return false; p+=n; size-=n; }
    return true;
}
#ifdef _WIN32
#include <windows.h>
struct V2;
using VInt = intptr_t;
using VDispatch = VInt (__cdecl *)(V2*, int32_t, int32_t, VInt, void*, float);
using VProcess = void (__cdecl *)(V2*, float**, float**, int32_t);
using VParamSet = void (__cdecl *)(V2*, int32_t, float);
using VParamGet = float (__cdecl *)(V2*, int32_t);
struct V2 {
    int32_t magic;
    VDispatch dispatch;
    VProcess process;
    VParamSet setParameter;
    VParamGet getParameter;
    int32_t programs, params, inputs, outputs, flags;
    VInt reserved1, reserved2;
    int32_t initialDelay, realQualities, offQualities;
    float ioRatio;
    void *object, *user;
    int32_t uniqueID, version;
    VProcess replacing;
    void* doubleReplacing;
    char future[56];
};
static double v2Rate=44100;
static VInt __cdecl hostCallback(V2*, int32_t op, int32_t, VInt, void*, float) {
    switch(op) {
        case 1: return 2400;
        case 16: return static_cast<VInt>(v2Rate);
        case 17: return 8192;
        case 23: case 24: return 1;
        default: return 0;
    }
}
static int runV2(HMODULE lib, double rate) {
    using Entry=V2* (__cdecl *)(decltype(&hostCallback));
    auto entry=reinterpret_cast<Entry>(GetProcAddress(lib,"VSTPluginMain"));
    if(!entry) entry=reinterpret_cast<Entry>(GetProcAddress(lib,"main"));
    if(!entry) return 3;
    v2Rate=rate;
    V2* p=entry(hostCallback);
    if(!p || p->magic!=0x56737450 || !p->dispatch) return 4;
    p->dispatch(p,0,0,0,nullptr,0);
    if(p->inputs!=2 || p->outputs!=2 || (!p->replacing && !p->process)) {
        p->dispatch(p,1,0,0,nullptr,0); return 5;
    }
    p->dispatch(p,10,0,0,nullptr,static_cast<float>(rate));
    p->dispatch(p,11,0,8192,nullptr,0);
    p->dispatch(p,12,0,1,nullptr,0);
    p->dispatch(p,71,0,0,nullptr,0);
    Header h{};
    int result=0;
    while(readExact(&h,sizeof(h))) {
        if(std::memcmp(h.magic,"VST1",4)!=0 || h.channels!=2 || !h.frames || h.frames>8192) { result=6; break; }
        std::vector<float> samples(h.frames*2), l(h.frames), r(h.frames), ol(h.frames), orr(h.frames);
        if(!readExact(samples.data(),samples.size()*sizeof(float))) { result=7; break; }
        for(uint32_t i=0;i<h.frames;++i) { l[i]=samples[2*i]; r[i]=samples[2*i+1]; }
        float* in[]={l.data(),r.data()}; float* out[]={ol.data(),orr.data()};
        auto process=(p->flags & 16) && p->replacing ? p->replacing : p->process;
        if(!process) { result=5; break; }
        process(p,in,out,static_cast<int32_t>(h.frames));
        for(uint32_t i=0;i<h.frames;++i) { samples[2*i]=ol[i]; samples[2*i+1]=orr[i]; }
        if(std::fwrite(&h,1,sizeof(h),stdout)!=sizeof(h) ||
           std::fwrite(samples.data(),sizeof(float),samples.size(),stdout)!=samples.size() ||
           std::fflush(stdout)!=0) { result=8; break; }
    }
    p->dispatch(p,72,0,0,nullptr,0);
    p->dispatch(p,12,0,0,nullptr,0);
    p->dispatch(p,1,0,0,nullptr,0);
    return result;
}
#endif

int main(int argc, char** argv) {
    if(argc != 3) return 2;
#ifdef _WIN32
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
#endif
    juce::ScopedJuceInitialiser_GUI gui;
    const double rate=std::atof(argv[2]);
    if(rate<8000 || rate>192000) return 2;
#ifdef _WIN32
    auto path=juce::String::fromUTF8(argv[1]);
    if(path.endsWithIgnoreCase(".dll")) {
        auto lib=LoadLibraryW(path.toWideCharPointer());
        if(!lib) return 9;
        if(GetProcAddress(lib,"VSTPluginMain") || GetProcAddress(lib,"main")) {
            int result=runV2(lib,rate);
            FreeLibrary(lib);
            return result;
        }
        FreeLibrary(lib);
    }
#endif
    juce::AudioPluginFormatManager formats;
    formats.addDefaultFormats();
    juce::OwnedArray<juce::PluginDescription> descriptions;
    for(auto* format : formats.getFormats())
        format->findAllTypesForFile(descriptions, juce::String::fromUTF8(argv[1]));
    if(descriptions.isEmpty()) return 3;
    juce::String error;
    auto plugin=formats.createPluginInstance(*descriptions[0], rate, 8192, error);
    if(!plugin) { std::fprintf(stderr,"%s\n",error.toRawUTF8()); return 4; }
    auto layout=plugin->getBusesLayout();
    if(layout.inputBuses.isEmpty() || layout.outputBuses.isEmpty()) return 5;
    layout.inputBuses.set(0,juce::AudioChannelSet::stereo());
    layout.outputBuses.set(0,juce::AudioChannelSet::stereo());
    for(int i=1;i<layout.inputBuses.size();++i) layout.inputBuses.set(i,juce::AudioChannelSet::disabled());
    for(int i=1;i<layout.outputBuses.size();++i) layout.outputBuses.set(i,juce::AudioChannelSet::disabled());
    if(!plugin->setBusesLayout(layout)) return 5;
    plugin->prepareToPlay(rate,8192);
    Header h{};
    while(readExact(&h,sizeof(h))) {
        if(std::memcmp(h.magic,"VST1",4)!=0 || h.channels!=2 || h.frames==0 || h.frames>8192) return 6;
        std::vector<float> samples(h.frames*2);
        if(!readExact(samples.data(),samples.size()*sizeof(float))) return 7;
        juce::AudioBuffer<float> buffer(2,static_cast<int>(h.frames));
        for(uint32_t i=0;i<h.frames;++i) {
            buffer.setSample(0,i,samples[i*2]);
            buffer.setSample(1,i,samples[i*2+1]);
        }
        juce::MidiBuffer midi;
        plugin->processBlock(buffer,midi);
        for(uint32_t i=0;i<h.frames;++i) {
            samples[i*2]=buffer.getSample(0,i);
            samples[i*2+1]=buffer.getSample(1,i);
        }
        if(std::fwrite(&h,1,sizeof(h),stdout)!=sizeof(h) ||
           std::fwrite(samples.data(),sizeof(float),samples.size(),stdout)!=samples.size() ||
           std::fflush(stdout)!=0) return 8;
    }
    plugin->releaseResources();
    return 0;
}
