#include<stdio.h>
#include<math.h>
#include<string.h>
#include<stdlib.h>
#define ll long long
#define uint unsigned int
#define ull unsigned long long
#define N 1000005
int max(int a,int b)
{
   if(a>b)return a;
   return b;
}
int min(int a,int b)
{
   if(a<b)return a;
   return b;
}
int gcd(int a,int b)
{
   if(b==0)return a;
   return gcd(b,a%b);
}
void swap(void *a,void *b,int data_type_size)
{
   unsigned char *p=(unsigned char *)a;
   unsigned char *q=(unsigned char *)b;
   unsigned char temp;
   while(data_type_size--)
   {
      temp=*p;
      *p=*q;
      *q=temp;
      p++;
      q++;
   }
}
char s[24];
int flag,sum;
int main()
{
   scanf("%s",s);
   for(int i=0;i<24;i++)
   {
   	  if(s[i]=='1')
   	  {
   	  	 sum++;
   	  	 if(sum==6)
   	  	 {
   	  	 	flag=1;
			break; 
		 }
	  }
	  else sum=0;
   }
   if(flag)printf("NO");
   else printf("YES");
   return 0;
}


