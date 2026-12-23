#include<iostream>
#include<cstdio>
#include<cmath>
#include<cstring>
#include<algorithm>
#define ll long long
#define uint unsigned int
#define ull unsigned long long
#define N 100005
#define eps 1e-6
using namespace std;
int n,m,num_ele,cnt;
char matter[205];
char ele[45][5];
double mat[45][45];
void readname(char *element){
	int len=0;
	for(;matter[cnt]>='a'&&matter[cnt]<='z';cnt++)
	{
		element[len++]=matter[cnt];
	}
	element[len]=0;
}
int readnum(){
	int num=0;
	for(;matter[cnt]>='0'&&matter[cnt]<='9';cnt++)
	{
		num=num*10+matter[cnt]-'0';
	}
	return num;
}
int checkele(char *element){
	for(int i=1;i<=num_ele;i++)
	{
		if(!strcmp(element,ele[i]))return i;
	}
	strcpy(ele[++num_ele],element);
	return num_ele;
}
void load(int no){
	int len=strlen(matter);
	char element[5];
	cnt=0;
	while(cnt<len)
	{
		
		readname(element);
		int num=readnum();
		int id=checkele(element);
		mat[id][no]=num;
	}
}
void check(){
	for(int i=1;i<=num_ele;i++)
	{
		for(int j=1;j<=m;j++)
		{
			printf("%lf ",mat[i][j]);
		}
		printf("\n");
	}
}
int iszero(double x){
	if(fabs(x)<eps)return 1;
	return 0;
}
int check_empty(int x,int y)
{
	for(int i=x;i<=num_ele;i++)
		if(!iszero(mat[i][y]))return i;
	return 0;
}
void swap_row(int x,int y)
{
	for(int i=1;i<=m;i++)
		swap(mat[x][i],mat[y][i]);
}
void gauss(int x,int y)
{
	if(x>num_ele||y>m)return;
	if(!check_empty(x,y))
	{
		gauss(x,y+1);
		return;
	}
	swap_row(x,check_empty(x,y));
	for(int i=x+1;i<=num_ele;i++)
	{
		if(iszero(mat[i][y]))continue;
		double mul=mat[i][y]/mat[x][y];
		for(int j=y;j<=m;j++)mat[i][j]-=mat[x][j]*mul;
	}
	gauss(x+1,y+1);
}
int rankmat()
{
	int r=0;
	for(int i=1;i<=num_ele;i++)
	{
		for(int j=1;j<=m;j++)
		{
			if(!iszero(mat[i][j]))
			{
				r++;
				break;
			}
		}
	}
	return r;
}
int main()
{
	scanf("%d",&n);
	while(n--)
	{
		scanf("%d",&m);num_ele=0;
		memset(ele,'\0',sizeof(ele));
		memset(mat,0,sizeof(mat));
		for(int i=1;i<=m;i++)
		{
			scanf("%s",matter);
			load(i);
		}
		gauss(1,1);
		//check();
		if(rankmat()<m)printf("Y\n");
		else printf("N\n");
	}
    return 0;
}





