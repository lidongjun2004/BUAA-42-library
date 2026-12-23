#include<iostream>
#include<cstdio>
#include<cmath>
#include<cstring>
#include<algorithm>
#define ll long long
#define uint unsigned int
#define ull unsigned long long
#define N 10005
using namespace std;
int n,m,suma,sumb,sums;
char a[N][15],b[N][15];
char word[15];
void decap(char *s)
{
	for(int i=0;i<strlen(s);i++)
	{
		if(s[i]>='A'&&s[i]<='Z')s[i]+=32;
	}
}
void add(char (*list)[15],char *s,int *len)
{
	for(int i=1;i<=*len;i++)
	{
		if(!strcmp(list[i],s))return;
	}
	strcpy(list[++*len],s);
}
int main()
{
    scanf("%d%d",&n,&m);
    for(int i=1;i<=n;i++)
    {
    	scanf("%s",word);
    	decap(word);
    	add(a,word,&suma);
	}
	for(int i=1;i<=m;i++)
    {
    	scanf("%s",word);
    	decap(word);
    	add(b,word,&sumb);
	}
	for(int i=1;i<=suma;i++)
	{
		for(int j=1;j<=sumb;j++)
		{
			if(!strcmp(a[i],b[j]))
			{
				sums++;
				break;
			}
		}
	}
	printf("%d\n%d",sums,suma+sumb-sums);
    return 0;
}





