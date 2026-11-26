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
int main(int argc, char** argv) {
    if(argc != 3) return 2;
#ifdef _WIN32
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
#endif
    juce::ScopedJuceInitialiser_GUI gui;
    const double rate=std::atof(argv[2]);
    if(rate<8000 || rate>192000) return 2;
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
