#include<bits/stdc++.h>
#define ll long long
#define uint unsigned int
#define ull unsigned long long
#define max(a,b) ((a)>(b))?(a):(b)
#define min(a,b) ((a)<(b))?(a):(b)
#define N 100005
using namespace std;
ll n,p[N];
ll s,c[N];
ll cnt,train_min=N*10; 
int main()
{
	scanf("%lld%lld",&n,&s);
	for(int i=1;i<=n;i++)
	{
		scanf("%lld%lld",&p[i],&c[i]);
		cnt+=c[i];
		train_min=min(train_min,p[i]);
	}
	if(s>cnt)s=cnt;
	ans+=s*train_min;
	for(int i=1;i<=n;i++)
	{
		ans+=c[i]*(p[i]-train_min)
	}
    return 0;
}






