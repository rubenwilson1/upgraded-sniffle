#include <stdint.h>
#include <stddef.h>
typedef struct Effect Effect;
typedef intptr_t (__cdecl *Dispatch)(Effect*,int32_t,int32_t,intptr_t,void*,float);
typedef void (__cdecl *Process)(Effect*,float**,float**,int32_t);
struct Effect {
 int32_t magic; Dispatch dispatch; Process process; void *set, *get;
 int32_t programs, params, inputs, outputs, flags;
 intptr_t reserved1,reserved2; int32_t delay,real,off; float ratio;
 void *object,*user; int32_t id,version; Process replacing; void *no_double; char future[56];
};
static intptr_t __cdecl dispatch(Effect *e,int32_t op,int32_t idx,intptr_t val,void *p,float f){return op==58?2400:1;}
static void __cdecl process(Effect *e,float **in,float **out,int32_t n){for(int i=0;i<n;i++){out[0][i]=.5f*in[0][i];out[1][i]=.5f*in[1][i];}}
static Effect fx={.magic=0x56737450,.dispatch=dispatch,.process=process,.inputs=2,.outputs=2,.flags=16,.replacing=process};
__declspec(dllexport) Effect* __cdecl VSTPluginMain(Dispatch host){return &fx;}
